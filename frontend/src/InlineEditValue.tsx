import type { ReactNode, Ref } from "react";
import { Pencil } from "lucide-react";
import { Button } from "react-aria-components";

export function InlineEditAction({
  children,
  label,
  action,
  press,
  buttonRef,
  disabled,
}: {
  children: ReactNode;
  label: string;
  action: "edit" | "cancel" | "delete";
  press?: () => void;
  buttonRef?: Ref<HTMLButtonElement>;
  disabled?: boolean;
}) {
  return (
    <Button
      type="button"
      className="icon-btn inline-edit-action"
      data-action={action}
      ref={buttonRef}
      aria-label={label}
      render={(props) => <button {...props} title={label} />}
      isDisabled={disabled}
      onPress={press}
    >
      {children}
    </Button>
  );
}

export function InlineEditTrigger({
  children,
  label,
  edit,
  id,
  buttonRef,
  disabled,
}: {
  children: ReactNode;
  label: string;
  edit: () => void;
  id?: string;
  buttonRef?: Ref<HTMLButtonElement>;
  disabled?: boolean;
}) {
  return (
    <Button
      id={id}
      className="inline-edit-trigger"
      ref={buttonRef}
      aria-label={label}
      onPress={edit}
      isDisabled={disabled}
    >
      {children}
    </Button>
  );
}

export function InlineEditValue({
  children,
  label,
  edit,
  buttonRef,
  className = "",
}: {
  children: ReactNode;
  label: string;
  edit: () => void;
  buttonRef?: Ref<HTMLButtonElement>;
  className?: string;
}) {
  return (
    <div className={`inline-edit-value ${className}`}>
      {children}
      <InlineEditAction
        label={label}
        action="edit"
        press={edit}
        buttonRef={buttonRef}
      >
        <Pencil size="1.0625rem" aria-hidden="true" />
      </InlineEditAction>
    </div>
  );
}
