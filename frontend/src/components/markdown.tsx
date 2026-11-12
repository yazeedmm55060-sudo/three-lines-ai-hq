"use client";

import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

/** Renders an agent answer. react-markdown never injects raw HTML, so model output cannot
 *  run script in the page; links open in a new tab without referrer. */
export function Markdown({ text }: { text: string }) {
  return (
    <div className="prose-hq" dir="auto">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a: ({ children, href }) => (
            <a href={href} target="_blank" rel="noopener noreferrer nofollow">
              {children}
            </a>
          ),
        }}
      >
        {text}
      </ReactMarkdown>
    </div>
  );
}
