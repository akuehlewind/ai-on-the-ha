import { ArrowRight } from "lucide-react";
import { Button } from "react-aria-components";

export function CardAction({
  label,
  onPress,
  attention = false,
}: {
  label: string;
  onPress?: () => void;
  attention?: boolean;
}) {
  const className = "card-action" + (attention ? " attention" : "");
  const content = (
    <>
      <span>{label}</span>
      <ArrowRight size="1rem" aria-hidden="true" />
    </>
  );
  return onPress ? (
    <Button className={className} onPress={onPress}>
      {content}
    </Button>
  ) : (
    <span className={className}>{content}</span>
  );
}
