"""LangGraph workflow: plan -> dispatch (parallel, dependency-ordered) -> validate -> consolidate.

Guard rails, all enforced in code rather than left to the model:
  * depth      - an agent can delegate only while depth < MAX_AGENT_DEPTH, never to itself
                 or to an agent already on its call stack (no A -> B -> A loops);
  * volume     - MAX_AGENT_CALLS specialist runs and a token budget per workflow;
  * time       - a timeout per agent run and one for the whole workflow;
  * retries    - retryable failures (rate limit, 5xx, network, timeout) are retried with
                 backoff up to MAX_RETRIES; everything else fails the task immediately;
  * recursion  - the graph itself runs under a fixed LangGraph recursion limit;
  * cancellation - checked before every model call and tool call."""
from __future__ import annotations

import asyncio
import json
import time
from contextlib import asynccontextmanager
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from ..agents.base import AgentError, FinishTool, ToolRefused, run_llm_loop
from ..agents.ceo import CONSOLIDATION_PROMPT, PLANNING_PROMPT
from ..agents.registry import SPECIALISTS, get_definition
from ..agents.runner import execute_specialist
from ..agents.schemas import AgentTaskInput, DependencyResult, Plan
from ..events import bus
from ..providers import ProviderError
from . import store
from .context import AgentRun, LimitExceeded, RunContext, WorkflowCancelled

TASK_FAILURES = (AgentError, ProviderError, LimitExceeded, asyncio.TimeoutError)


class WFState(TypedDict, total=False):
    request: str
    history: list[dict[str, str]]
    plan: dict[str, Any] | None
    tasks: dict[str, dict[str, Any]]
    direct_response: str | None
    validation: dict[str, Any] | None
    validation_round: int
    final: str | None


def _wf(ctx: RunContext) -> str:
    return str(ctx.workflow_id)


@asynccontextmanager
async def traced(ctx: RunContext, node: str, *, agent_key: str | None = None, task_id=None,
                 detail: dict | None = None, run: AgentRun | None = None):
    """Record one execution-trace step, with duration, tokens and outcome."""
    seq = ctx.next_seq()
    started = time.perf_counter()
    step_id = await store.start_step(
        workflow_id=ctx.workflow_id, seq=seq, node=node, agent_key=agent_key, task_id=task_id, detail=detail
    )
    bus.publish("step.started", workflow_id=_wf(ctx), seq=seq, node=node, agent=agent_key,
                task_id=str(task_id) if task_id else None)
    info: dict[str, Any] = {}
    status = "ok"
    try:
        yield info
    except (WorkflowCancelled, asyncio.CancelledError):
        status = "cancelled"
        raise
    except BaseException as exc:
        status = "error"
        info["error"] = f"{type(exc).__name__}: {exc}"[:500]
        raise
    finally:
        duration_ms = int((time.perf_counter() - started) * 1000)
        usage = run.usage if run else None
        await store.finish_step(
            step_id,
            status=status,
            detail=info or None,
            input_tokens=(usage.input_tokens + usage.cache_read_tokens + usage.cache_write_tokens) if usage else 0,
            output_tokens=usage.output_tokens if usage else 0,
            duration_ms=duration_ms,
        )
        bus.publish("step.finished", workflow_id=_wf(ctx), seq=seq, node=node, agent=agent_key,
                    status=status, duration_ms=duration_ms, task_id=str(task_id) if task_id else None)


async def _with_retries(ctx: RunContext, fn):
    """Retry policy for the CEO's own model calls."""
    attempt = 0
    while True:
        attempt += 1
        ctx.check_cancelled()
        try:
            return await fn()
        except (ProviderError, AgentError) as exc:
            if not exc.retryable or attempt > ctx.settings.max_retries:
                raise
            await asyncio.sleep(min(ctx.settings.retry_backoff_s * 2 ** (attempt - 1), 20))


def validate_plan(plan: Plan, enabled: list[str], max_subtasks: int) -> list[str]:
    problems: list[str] = []
    if not plan.subtasks:
        if not (plan.direct_response or "").strip():
            problems.append("Provide subtasks, or a direct_response when no specialist is needed.")
        return problems
    if len(plan.subtasks) > max_subtasks:
        problems.append(f"At most {max_subtasks} subtasks are allowed; you sent {len(plan.subtasks)}.")
    keys = [t.key for t in plan.subtasks]
    if len(set(keys)) != len(keys):
        problems.append("Subtask keys must be unique.")
    allowed = [a for a in SPECIALISTS if a in enabled]
    for t in plan.subtasks:
        if t.agent not in allowed:
            problems.append(f"Subtask {t.key}: agent '{t.agent}' is not available. Choose from: {', '.join(allowed)}.")
        for dep in t.depends_on:
            if dep == t.key:
                problems.append(f"Subtask {t.key} depends on itself.")
            elif dep not in keys:
                problems.append(f"Subtask {t.key} depends on unknown key '{dep}'.")
    if not problems:  # dependency cycle check (Kahn)
        deps = {t.key: set(t.depends_on) for t in plan.subtasks}
        done: set[str] = set()
        while True:
            ready = [k for k, d in deps.items() if k not in done and d <= done]
            if not ready:
                break
            done.update(ready)
        if len(done) != len(deps):
            problems.append("The depends_on relations form a cycle.")
    return problems


def _report_for_prompt(task: dict[str, Any]) -> dict[str, Any]:
    out = {
        "task": task["key"],
        "agent": task["agent"],
        "title": task["title"],
        "status": task["status"],
    }
    if task["status"] == "completed":
        out["report"] = task.get("report")
        v = task.get("validation") or {}
        out["validation_notes"] = v.get("notes", [])
        out["pending_approvals"] = v.get("approvals", [])
    else:
        out["error"] = task.get("error")
    return out


def build_graph(ctx: RunContext):
    settings = ctx.settings

    # ------------------------------------------------------------------ delegation
    async def delegate(caller: AgentRun, target: str, question: str) -> dict[str, Any]:
        if target == "ceo" or target not in SPECIALISTS:
            raise ToolRefused(f"'{target}' is not a specialist you can ask.")
        if target not in ctx.enabled_agents():
            raise ToolRefused(f"The {target} agent is disabled.")
        if target in caller.chain:
            raise ToolRefused(f"The {target} agent is already part of this request chain; asking it again would loop.")
        if caller.depth >= settings.max_agent_depth:
            raise ToolRefused(f"Delegation depth limit ({settings.max_agent_depth}) reached.")
        ctx.check_cancelled()
        ctx.reserve_agent_call()
        task_id = await store.create_task(
            workflow_id=ctx.workflow_id,
            key=f"{caller.agent_key}>{target}#{ctx.agent_calls}",
            agent_key=target,
            title=question[:200],
            instructions=question,
            origin="agent_request",
            requested_by=caller.agent_key,
            parent_task_id=caller.task_id,
            depth=caller.depth + 1,
        )
        bus.publish("agent.message", workflow_id=_wf(ctx), sender=caller.agent_key, recipient=target,
                    kind="request", text=question[:400], task_id=str(task_id))
        sub = AgentRun(ctx=ctx, agent_key=target, task_id=task_id, depth=caller.depth + 1,
                       chain=caller.chain + (target,))
        await store.update_task(task_id, status="running", attempt=1, started_at=store.now())
        bus.publish("task.updated", workflow_id=_wf(ctx), task_id=str(task_id), agent=target, status="running",
                    title=question[:200], origin="agent_request")
        try:
            async with traced(ctx, "agent", agent_key=target, task_id=task_id,
                              detail={"requested_by": caller.agent_key, "depth": sub.depth}, run=sub):
                outcome = await asyncio.wait_for(
                    execute_specialist(
                        sub,
                        AgentTaskInput(title=question[:200], instructions=question,
                                       original_request=ctx.request, requested_by=caller.agent_key),
                    ),
                    timeout=settings.agent_timeout_s,
                )
        except TASK_FAILURES as exc:
            message = "timed out" if isinstance(exc, asyncio.TimeoutError) else str(exc)
            await store.update_task(task_id, status="failed", error=message[:1000], finished_at=store.now(),
                                    input_tokens=sub.usage.input_tokens + sub.usage.cache_read_tokens,
                                    output_tokens=sub.usage.output_tokens)
            bus.publish("task.updated", workflow_id=_wf(ctx), task_id=str(task_id), agent=target, status="failed")
            raise ToolRefused(f"The {target} agent could not answer: {message}") from exc
        await store.update_task(
            task_id, status="completed", result=outcome.report, validation=outcome.validation,
            finished_at=store.now(),
            input_tokens=sub.usage.input_tokens + sub.usage.cache_read_tokens,
            output_tokens=sub.usage.output_tokens,
        )
        # The evidence the delegate gathered now backs the caller's citations too.
        caller.retrieved_chunks.update(sub.retrieved_chunks)
        caller.data_sources.update(sub.data_sources)
        caller.approvals.extend(sub.approvals)
        bus.publish("task.updated", workflow_id=_wf(ctx), task_id=str(task_id), agent=target, status="completed")
        bus.publish("agent.message", workflow_id=_wf(ctx), sender=target, recipient=caller.agent_key,
                    kind="response", text=str(outcome.report.get("summary", ""))[:400], task_id=str(task_id))
        return {
            "agent": target,
            "summary": outcome.report.get("summary"),
            "findings": outcome.report.get("findings", []),
            "metrics": outcome.report.get("metrics", []),
            "open_questions": outcome.report.get("open_questions", []),
            "confidence": outcome.report.get("confidence"),
            "validation_notes": outcome.validation.get("notes", []),
        }

    ctx.delegate = delegate

    # ------------------------------------------------------------------ plan
    async def plan_node(state: WFState) -> dict[str, Any]:
        ctx.check_cancelled()
        enabled = ctx.enabled_agents()
        roster = "\n".join(
            f"- {key} ({get_definition(key).name}): {get_definition(key).description}"
            for key in SPECIALISTS
            if key in enabled
        ) or "(no specialist is enabled)"
        system = PLANNING_PROMPT.format(roster=roster, max_subtasks=settings.max_subtasks)
        history = state.get("history") or []
        parts = []
        if history:
            parts.append("Earlier in this conversation:")
            parts += [f"[{m['role']}] {m['content']}" for m in history]
            parts.append("")
        parts.append(f"Current request:\n{state['request']}")
        cfg = ctx.agent_configs.get("ceo")
        run = AgentRun(ctx=ctx, agent_key="ceo", task_id=None, depth=0, chain=("ceo",))
        finish = FinishTool(
            "submit_plan",
            "Submit the plan: either subtasks for the specialists or a direct_response.",
            Plan,
            validator=lambda p: validate_plan(p, enabled, settings.max_subtasks),
        )
        async with traced(ctx, "plan", agent_key="ceo", run=run) as info:
            result = await _with_retries(
                ctx,
                lambda: run_llm_loop(
                    run, system=system, user_text="\n".join(parts), tools=[], finish=finish,
                    provider_name=cfg.provider if cfg else None, model=cfg.model if cfg else None,
                    effort=cfg.effort if cfg else None,
                ),
            )
            if result.output is None:
                plan = Plan(reasoning="The CEO answered directly.", subtasks=[],
                            direct_response=result.text or "I could not produce a plan for this request.")
            else:
                plan = result.output  # type: ignore[assignment]
            info["subtasks"] = len(plan.subtasks)
            info["model"] = run.model_used

        tasks: dict[str, dict[str, Any]] = {}
        for t in plan.subtasks:
            task_id = await store.create_task(
                workflow_id=ctx.workflow_id, key=t.key, agent_key=t.agent, title=t.title,
                instructions=t.instructions, depends_on=t.depends_on,
            )
            tasks[t.key] = {
                "id": str(task_id), "key": t.key, "agent": t.agent, "title": t.title,
                "instructions": t.instructions, "depends_on": list(t.depends_on),
                "status": "pending", "attempts": 0, "report": None, "validation": None, "error": None,
            }
            bus.publish("agent.message", workflow_id=_wf(ctx), sender="ceo", recipient=t.agent,
                        kind="assign", text=t.title, task_id=str(task_id))
            bus.publish("task.updated", workflow_id=_wf(ctx), task_id=str(task_id), agent=t.agent,
                        status="pending", title=t.title, origin="plan")
        plan_dict = plan.model_dump(mode="json")
        await store.update_workflow(ctx.workflow_id, plan=plan_dict)
        bus.publish("workflow.plan", workflow_id=_wf(ctx), plan=plan_dict)
        direct = (plan.direct_response or "").strip() if not plan.subtasks else None
        return {"plan": plan_dict, "tasks": tasks, "direct_response": direct, "validation_round": 0}

    def route_after_plan(state: WFState) -> str:
        return "dispatch" if state.get("tasks") else "consolidate"

    # ------------------------------------------------------------------ dispatch
    semaphore = asyncio.Semaphore(settings.max_parallel_agents)

    async def run_task(task: dict[str, Any], all_tasks: dict[str, dict[str, Any]]) -> None:
        import uuid as _uuid

        task_id = _uuid.UUID(task["id"])
        context = []
        for dep_key in task["depends_on"]:
            dep = all_tasks[dep_key]
            rep = dep.get("report") or {}
            context.append(DependencyResult(task_key=dep_key, agent=dep["agent"], title=dep["title"],
                                            summary=str(rep.get("summary", "")), findings=rep.get("findings", [])))
        instructions = task["instructions"]
        if task.get("feedback"):
            instructions += "\n\nNote from the orchestrator: " + task["feedback"]
        task_input = AgentTaskInput(title=task["title"], instructions=instructions,
                                    original_request=ctx.request, requested_by="ceo", context=context)
        async with semaphore:
            while True:
                ctx.check_cancelled()
                task["attempts"] += 1
                run = AgentRun(ctx=ctx, agent_key=task["agent"], task_id=task_id, depth=1,
                               chain=("ceo", task["agent"]))
                error: str | None = None
                retryable = False
                try:
                    ctx.reserve_agent_call()
                    await store.update_task(task_id, status="running", attempt=task["attempts"],
                                            started_at=store.now(), error=None)
                    bus.publish("task.updated", workflow_id=_wf(ctx), task_id=task["id"], agent=task["agent"],
                                status="running", title=task["title"], attempt=task["attempts"])
                    async with traced(ctx, "agent", agent_key=task["agent"], task_id=task_id,
                                      detail={"task": task["key"], "attempt": task["attempts"]}, run=run) as info:
                        outcome = await asyncio.wait_for(execute_specialist(run, task_input),
                                                         timeout=settings.agent_timeout_s)
                        info["model"] = run.model_used
                        info["tool_calls"] = run.tool_calls
                except asyncio.TimeoutError:
                    error, retryable = f"Timed out after {settings.agent_timeout_s:.0f}s.", True
                except (AgentError, ProviderError) as exc:
                    error, retryable = str(exc), exc.retryable
                except LimitExceeded as exc:
                    error, retryable = str(exc), False
                tokens = {"input_tokens": run.usage.input_tokens + run.usage.cache_read_tokens,
                          "output_tokens": run.usage.output_tokens}
                if error is None:
                    task.update(status="completed", report=outcome.report, validation=outcome.validation, error=None)
                    await store.update_task(task_id, status="completed", result=outcome.report,
                                            validation=outcome.validation, finished_at=store.now(), **tokens)
                    bus.publish("task.updated", workflow_id=_wf(ctx), task_id=task["id"], agent=task["agent"],
                                status="completed", title=task["title"])
                    bus.publish("agent.message", workflow_id=_wf(ctx), sender=task["agent"], recipient="ceo",
                                kind="report", text=str(outcome.report.get("summary", ""))[:400], task_id=task["id"])
                    return
                if retryable and task["attempts"] <= settings.max_retries:
                    bus.publish("task.updated", workflow_id=_wf(ctx), task_id=task["id"], agent=task["agent"],
                                status="retrying", title=task["title"], error=error, attempt=task["attempts"])
                    await asyncio.sleep(min(settings.retry_backoff_s * 2 ** (task["attempts"] - 1), 20))
                    continue
                task.update(status="failed", error=error)
                await store.update_task(task_id, status="failed", error=error[:1000], finished_at=store.now(), **tokens)
                bus.publish("task.updated", workflow_id=_wf(ctx), task_id=task["id"], agent=task["agent"],
                            status="failed", title=task["title"], error=error)
                return

    async def dispatch_node(state: WFState) -> dict[str, Any]:
        import uuid as _uuid

        ctx.check_cancelled()
        tasks = {k: dict(v) for k, v in state["tasks"].items()}
        for t in tasks.values():
            if t["status"] == "pending" and any(
                tasks[d]["status"] in ("failed", "skipped", "cancelled") for d in t["depends_on"]
            ):
                t.update(status="skipped", error="Skipped because a task it depends on did not complete.")
                await store.update_task(_uuid.UUID(t["id"]), status="skipped", error=t["error"], finished_at=store.now())
                bus.publish("task.updated", workflow_id=_wf(ctx), task_id=t["id"], agent=t["agent"], status="skipped")
        ready = [t for t in tasks.values()
                 if t["status"] == "pending" and all(tasks[d]["status"] == "completed" for d in t["depends_on"])]
        async with traced(ctx, "dispatch", detail={"tasks": [t["key"] for t in ready]}):
            await asyncio.gather(*(run_task(t, tasks) for t in ready))
        ctx.check_cancelled()
        return {"tasks": tasks}

    def _has_runnable(tasks: dict[str, dict[str, Any]]) -> bool:
        return any(t["status"] == "pending" for t in tasks.values())

    def route_after_dispatch(state: WFState) -> str:
        return "dispatch" if _has_runnable(state["tasks"]) else "validate"

    # ------------------------------------------------------------------ validate
    async def validate_node(state: WFState) -> dict[str, Any]:
        import uuid as _uuid

        ctx.check_cancelled()
        tasks = {k: dict(v) for k, v in state["tasks"].items()}
        round_no = state.get("validation_round", 0)
        async with traced(ctx, "validate") as info:
            summary = {"completed": 0, "failed": 0, "skipped": 0, "downgraded_claims": 0, "redo": []}
            for t in tasks.values():
                if t["status"] == "completed":
                    summary["completed"] += 1
                    v = t.get("validation") or {}
                    summary["downgraded_claims"] += v.get("downgraded", 0)
                    # One bounded redo for an answer that ignored the output schema.
                    if v.get("unstructured") and round_no == 0 and ctx.agent_calls < settings.max_agent_calls:
                        t.update(status="pending", feedback="Your previous answer was plain text. "
                                 "Finish by calling submit_report with the structured result.")
                        await store.update_task(_uuid.UUID(t["id"]), status="pending")
                        summary["redo"].append(t["key"])
                elif t["status"] == "failed":
                    summary["failed"] += 1
                elif t["status"] == "skipped":
                    summary["skipped"] += 1
            info.update(summary)
        bus.publish("workflow.validated", workflow_id=_wf(ctx), **summary)
        return {"tasks": tasks, "validation": summary, "validation_round": round_no + 1}

    def route_after_validate(state: WFState) -> str:
        return "dispatch" if _has_runnable(state["tasks"]) else "consolidate"

    # ------------------------------------------------------------------ consolidate
    async def consolidate_node(state: WFState) -> dict[str, Any]:
        ctx.check_cancelled()
        direct = state.get("direct_response")
        if direct:
            async with traced(ctx, "consolidate", agent_key="ceo", detail={"direct": True}):
                pass
            return {"final": direct}
        reports = [_report_for_prompt(t) for t in state["tasks"].values()]
        payload = json.dumps(reports, ensure_ascii=False, default=str)
        if len(payload) > 120_000:
            payload = payload[:120_000] + "…[truncated]"
        user_text = (
            f"User request:\n{state['request']}\n\n"
            f"Specialist results (JSON):\n{payload}\n\n"
            f"Validation summary: {json.dumps(state.get('validation') or {}, ensure_ascii=False)}"
        )
        cfg = ctx.agent_configs.get("ceo")
        run = AgentRun(ctx=ctx, agent_key="ceo", task_id=None, depth=0, chain=("ceo",))
        async with traced(ctx, "consolidate", agent_key="ceo", run=run) as info:
            result = await _with_retries(
                ctx,
                lambda: run_llm_loop(
                    run, system=CONSOLIDATION_PROMPT, user_text=user_text, tools=[], finish=None,
                    provider_name=cfg.provider if cfg else None, model=cfg.model if cfg else None,
                    effort=cfg.effort if cfg else None,
                ),
            )
            info["model"] = run.model_used
        final = result.text.strip()
        if not final:
            raise AgentError("The CEO agent returned an empty final answer.", code="empty_answer")
        return {"final": final}

    graph = StateGraph(WFState)
    graph.add_node("plan", plan_node)
    graph.add_node("dispatch", dispatch_node)
    graph.add_node("validate", validate_node)
    graph.add_node("consolidate", consolidate_node)
    graph.add_edge(START, "plan")
    graph.add_conditional_edges("plan", route_after_plan, {"dispatch": "dispatch", "consolidate": "consolidate"})
    graph.add_conditional_edges("dispatch", route_after_dispatch, {"dispatch": "dispatch", "validate": "validate"})
    graph.add_conditional_edges("validate", route_after_validate, {"dispatch": "dispatch", "consolidate": "consolidate"})
    graph.add_edge("consolidate", END)
    return graph.compile()


def recursion_limit(ctx: RunContext) -> int:
    """Upper bound on graph steps: plan + one dispatch per task, twice (one redo round) + validate x2 + consolidate."""
    return 6 + 2 * (ctx.settings.max_subtasks + 1)
