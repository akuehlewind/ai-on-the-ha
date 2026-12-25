import { ChevronDown } from "lucide-react";
import {
  Button,
  Label,
  ListBox,
  ListBoxItem,
  Popover,
  Select,
  SelectValue,
} from "react-aria-components";

export function SelectField({
  label,
  value,
  options,
  change,
  isDisabled = false,
  popoverClassName = "",
}: {
  label: string;
  value: string;
  options: readonly (string | { id: string; label: string })[];
  change: (value: string) => void;
  isDisabled?: boolean;
  popoverClassName?: string;
}) {
  return (
    <Select
      className="select-field"
      isDisabled={isDisabled}
      selectedKey={value}
      onSelectionChange={(key) => {
        if (typeof key === "string") change(key);
      }}
    >
      <Label>{label}</Label>
      <Button className="select-field-trigger">
        <SelectValue />
        <ChevronDown size="1rem" aria-hidden="true" />
      </Button>
      <Popover className={`select-field-popover ${popoverClassName}`}>
        <ListBox>
          {options.map((option) => {
            const { id, label } =
              typeof option === "string"
                ? { id: option, label: option }
                : option;
            return (
              <ListBoxItem key={id} id={id}>
                {label}
              </ListBoxItem>
            );
          })}
        </ListBox>
      </Popover>
    </Select>
  );
}
