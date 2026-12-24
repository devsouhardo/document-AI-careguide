"use client";

import { Menu } from "@base-ui/react/menu";
import { Check, Contrast, Monitor, Moon, Sun } from "lucide-react";
import { useSyncExternalStore } from "react";

import { buttonVariants } from "@/components/ui/button";
import { chooseTheme, currentTheme, onTheme, type Theme, THEMES } from "@/lib/theme";

const LOOKS = {
  light: { name: "Light", Icon: Sun },
  dark: { name: "Dark", Icon: Moon },
  system: { name: "Same as device", Icon: Monitor },
};

/** Light, dark, or as the device has it. */
export function ThemeMenu({ className }: { className?: string }) {
  const theme = useSyncExternalStore<Theme>(onTheme, currentTheme, () => "system");
  const { name } = LOOKS[theme];
  // A screen alone says nothing about colors. In the menu, its name is beside it.
  const Icon = theme === "system" ? Contrast : LOOKS[theme].Icon;
  return (
    <Menu.Root modal={false}>
      <Menu.Trigger
        aria-label={`Theme: ${name}`}
        title="Theme"
        className={buttonVariants({
          variant: "ghost",
          size: "sm",
          className: ["size-8 px-0 pointer-coarse:size-11 pointer-coarse:px-0", className].join(" "),
        })}
      >
        <Icon aria-hidden="true" />
      </Menu.Trigger>
      <Menu.Portal>
        <Menu.Positioner align="end" sideOffset={6} className="z-30">
          <Menu.Popup
            aria-label="Theme"
            className="w-52 rounded-xl bg-card p-1.5 text-foreground shadow-sheet outline-none"
          >
            <Menu.RadioGroup value={theme} onValueChange={chooseTheme}>
              {THEMES.map((one) => {
                const { name, Icon } = LOOKS[one];
                return (
                  <Menu.RadioItem
                    key={one}
                    value={one}
                    closeOnClick
                    className="flex cursor-pointer items-center gap-3 rounded-lg p-2.5 text-sm font-medium outline-none data-highlighted:bg-muted pointer-coarse:min-h-11"
                  >
                    <Icon aria-hidden="true" className="flex-none text-muted-foreground" />
                    <span className="flex-1">{name}</span>
                    <Menu.RadioItemIndicator>
                      <Check aria-hidden="true" />
                    </Menu.RadioItemIndicator>
                  </Menu.RadioItem>
                );
              })}
            </Menu.RadioGroup>
          </Menu.Popup>
        </Menu.Positioner>
      </Menu.Portal>
    </Menu.Root>
  );
}
