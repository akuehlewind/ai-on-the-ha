import type { ReactNode } from "react";
import "./IconHeading.css";

export function IconHeading({
  icon,
  title,
  subtitle,
  color,
  as: Container = "div",
}: {
  icon: ReactNode;
  title: ReactNode;
  subtitle: ReactNode;
  color?: string;
  as?: "div" | "span";
}) {
  return (
    <Container className="icon-heading">
      <span
        className={`meter-symbol icon-heading-symbol ${color ?? ""}`}
        aria-hidden="true"
      >
        {icon}
      </span>
      <Container className="icon-heading-copy">
        {title}
        <span className="icon-heading-subtitle">{subtitle}</span>
      </Container>
    </Container>
  );
}
