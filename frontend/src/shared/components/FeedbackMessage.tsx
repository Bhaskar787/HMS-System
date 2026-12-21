import type { ReactNode } from "react";

type FeedbackMessageProps = {
  kind: "error" | "notice";
  children: ReactNode;
  className?: string;
};

export default function FeedbackMessage({ kind, children, className = "" }: FeedbackMessageProps) {
  return <p className={`${kind} ${className}`.trim()} role={kind === "error" ? "alert" : "status"}>{children}</p>;
}
