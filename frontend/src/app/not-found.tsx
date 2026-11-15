"use client";

import Link from "next/link";
import { useT } from "@/lib/i18n";

export default function NotFound() {
  const { t } = useT();
  return (
    <div className="flex min-h-screen items-center justify-center p-6">
      <div className="card max-w-md p-8 text-center">
        <div className="num text-4xl font-semibold text-accent">404</div>
        <h1 className="mt-2 text-lg font-semibold">{t("This page does not exist")}</h1>
        <p className="mt-2 text-sm text-muted">{t("The address may be mistyped, or the page was moved.")}</p>
        <Link
          href="/"
          className="mt-6 inline-flex h-10 items-center rounded-[10px] bg-gradient-to-b from-accent to-accent2 px-4 text-sm font-medium text-white"
        >
          {t("Back to the dashboard")}
        </Link>
      </div>
    </div>
  );
}
