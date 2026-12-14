import * as Dialog from "@radix-ui/react-dialog";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { useRef, useState, type ReactNode } from "react";
import { Icon, type IconName } from "./icons";
import { MEDIA, useCloseOnResize, useMedia } from "./media";

export type MenuEntry =
  | { key: string; label: string; icon?: IconName; selected?: boolean; onSelect: () => void; disabled?: boolean; destructive?: boolean; afterClose?: boolean }
  | "separator";

export type MenuPosition = { side: "top" | "bottom"; sideOffset: number; alignOffset: number };

interface MenuProps {
  label: string;
  items: MenuEntry[];
  /** Trigger content and class; the trigger is always a native button. */
  trigger: ReactNode;
  triggerClassName: string;
  align?: "start" | "end";
  position?: MenuPosition | undefined;
  contextTitle?: string;
  /** Controlled open state, so a right-click or long-press elsewhere can open the same menu. */
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
}

function useMenuOpen(props: MenuProps): [boolean, (open: boolean) => void] {
  const [inner, setInner] = useState(false);
  const open = props.open ?? inner;
  const setOpen = (next: boolean) => {
    if (props.open === undefined) setInner(next);
    props.onOpenChange?.(next);
  };
  return [open, setOpen];
}

/** An inline editor needs focus after Radix releases the sheet's focus trap. */
function useSelection() {
  const pending = useRef<(() => void) | null>(null);
  const origin = useRef<HTMLButtonElement>(null);
  return {
    origin,
    select(item: Exclude<MenuEntry, "separator">) {
      if (item.afterClose) pending.current = item.onSelect;
      else item.onSelect();
    },
    onCloseAutoFocus(event: Event) {
      const action = pending.current;
      if (!action) return;
      event.preventDefault();
      pending.current = null;
      // A following alert must remember a mounted control, not a removed menu item.
      origin.current?.focus({ preventScroll: true });
      action();
    },
  };
}

/**
 * Spec §3.3 and §3.4 rule 6: a glass dropdown from 600px up, an iOS-style action sheet below.
 * DropdownMenu runs with modal={false}; modal menus mount react-remove-scroll, whose injected
 * <style> the deployed CSP blocks.
 */
export function Menu(props: MenuProps) {
  const tablet = useMedia(MEDIA.tablet);
  return tablet ? <DropdownVariant {...props} /> : <ActionSheetVariant {...props} />;
}

function DropdownVariant(props: MenuProps) {
  const { label, items, trigger, triggerClassName, align = "end" } = props;
  const [open, setOpen] = useMenuOpen(props);
  const { select, onCloseAutoFocus, origin } = useSelection();
  useCloseOnResize(open, () => setOpen(false));
  return (
    <DropdownMenu.Root modal={false} open={open} onOpenChange={setOpen}>
      <DropdownMenu.Trigger asChild>
        <button ref={origin} type="button" className={triggerClassName} aria-label={label} title={label}>{trigger}</button>
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content onCloseAutoFocus={onCloseAutoFocus} className="menu material" align={align} sideOffset={6} {...props.position} collisionPadding={16} loop>
          {items.map((item, index) =>
            item === "separator" ? (
              <DropdownMenu.Separator key={`sep-${index}`} />
            ) : (
              <DropdownMenu.Item key={item.key} className={item.destructive ? "destructive" : undefined} disabled={item.disabled ?? false} onSelect={() => select(item)}>
                {item.icon ? <Icon name={item.icon} size={18} /> : null}
                <span className="menu-label">{item.label}</span>
                {item.selected ? <><span className="sr-only">（已选）</span><Icon name="check" size={18} /></> : null}
              </DropdownMenu.Item>
            ),
          )}
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}

function ActionSheetVariant(props: MenuProps) {
  const { label, items, trigger, triggerClassName } = props;
  const [open, setOpen] = useMenuOpen(props);
  const { select, onCloseAutoFocus, origin } = useSelection();
  const entries = items.filter((item): item is Exclude<MenuEntry, "separator"> => item !== "separator");
  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Trigger asChild>
        <button ref={origin} type="button" className={triggerClassName} aria-label={label} title={label} aria-haspopup="menu">{trigger}</button>
      </Dialog.Trigger>
      <Dialog.Portal>
        <div className="action-sheet-scrim" aria-hidden="true" />
        <Dialog.Content onCloseAutoFocus={onCloseAutoFocus} className="action-sheet" aria-describedby={undefined}>
          <div className="group material" data-context={props.contextTitle ? "" : undefined}>
            <Dialog.Title className={props.contextTitle ? "context-title" : "sr-only"}>{props.contextTitle || label}</Dialog.Title>
            <div role="menu" aria-label={label} onKeyDown={event => {
              const items = [...event.currentTarget.querySelectorAll<HTMLButtonElement>("button:enabled")];
              const index = items.indexOf(document.activeElement as HTMLButtonElement);
              const next = { ArrowDown: index + 1, ArrowUp: index - 1, Home: 0, End: items.length - 1 }[event.key];
              if (next === undefined || !items.length) return;
              event.preventDefault();
              items[(next + items.length) % items.length]?.focus();
            }}>
              {entries.map((item) => (
                <button
                  key={item.key}
                  type="button"
                  role="menuitem"
                  className={item.destructive ? "destructive" : undefined}
                  disabled={item.disabled}
                  onClick={() => {
                    setOpen(false);
                    select(item);
                  }}
                >
                  {props.contextTitle && item.icon ? <Icon name={item.icon} size={20} aria-hidden="true" /> : null}
                  <span className="menu-label">{item.label}</span>
                  {item.selected ? <><span className="sr-only">（已选）</span><Icon name="check" size={18} /></> : null}
                </button>
              ))}
            </div>
          </div>
          <div className="group material">
            <Dialog.Close asChild>
              <button type="button" className="cancel">取消</button>
            </Dialog.Close>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
