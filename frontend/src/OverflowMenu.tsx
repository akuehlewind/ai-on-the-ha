import {
  Button,
  Menu,
  MenuItem,
  MenuTrigger,
  Popover,
} from "react-aria-components";
import { Ellipsis } from "lucide-react";

type Action = {
  label: string;
  run: () => void;
  destructive?: boolean;
  disabled?: boolean;
};

export function OverflowMenu({
  label,
  actions,
  header = false,
}: {
  label: string;
  actions: Action[];
  header?: boolean;
}) {
  return (
    <MenuTrigger>
      <Button
        className={
          header
            ? "button secondary header-overflow"
            : "icon-btn overflow-trigger"
        }
        aria-label={label}
      >
        <Ellipsis size="1.125rem" aria-hidden="true" />
      </Button>
      <Popover className="overflow-popover" placement="bottom end" offset={6}>
        <Menu aria-label={label}>
          {actions.map((action) => (
            <MenuItem
              key={action.label}
              onAction={action.run}
              isDisabled={action.disabled}
              data-destructive={action.destructive || undefined}
            >
              {action.label}
            </MenuItem>
          ))}
        </Menu>
      </Popover>
    </MenuTrigger>
  );
}
