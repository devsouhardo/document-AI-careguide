"use client";

import { Menu } from "@base-ui/react/menu";
import { Ellipsis, type LucideIcon, RotateCcw, Trash2 } from "lucide-react";
import { type RefObject, useRef } from "react";

import { buttonVariants } from "@/components/ui/button";
import { day, type DocumentStatus } from "@/lib/documents";

import { DeleteFile } from "./delete-file";
import { ReadAll } from "./read-again";

/** Which of the rare actions a person is about to take. */
export type Choice = "read" | "delete";

const canRead = (file: DocumentStatus) => file.status === "done" && file.can_read_again;

/** What is rarely done with a file. */
export function More({
  file,
  button,
  onChoose,
}: {
  file: DocumentStatus;
  button: RefObject<HTMLButtonElement | null>;
  onChoose: (choice: Choice) => void;
}) {
  // Set before the menu closes, which would otherwise take the focus back.
  const hasChosen = useRef(false);
  const choose = (choice: Choice) => {
    hasChosen.current = true;
    onChoose(choice);
  };
  return (
    <Menu.Root
      modal={false}
      onOpenChange={(open) => {
        if (open) hasChosen.current = false;
      }}
    >
      <Menu.Trigger ref={button} className={buttonVariants({ variant: "outline" })}>
        <Ellipsis aria-hidden="true" className="size-4" />
        More
      </Menu.Trigger>
      <Menu.Portal>
        <Menu.Positioner align="end" sideOffset={6} className="z-30">
          <Menu.Popup
            finalFocus={() => !hasChosen.current}
            className="w-72 rounded-xl bg-card p-1.5 text-foreground shadow-sheet outline-none"
          >
            {canRead(file) && (
              <Item
                icon={RotateCcw}
                name="Read the file again"
                note="What you corrected stays"
                onClick={() => choose("read")}
              />
            )}
            <Item
              icon={Trash2}
              name="Delete this file"
              note={`Otherwise it is kept until ${day(file.kept_until)}`}
              isDangerous
              onClick={() => choose("delete")}
            />
          </Menu.Popup>
        </Menu.Positioner>
      </Menu.Portal>
    </Menu.Root>
  );
}

/** What was chosen, in the page, where it says what it will do before it does it. */
export function Chosen({
  file,
  choice,
  onClose,
  onChanged,
}: {
  file: DocumentStatus;
  choice: Choice;
  onClose: () => void;
  onChanged: () => void;
}) {
  if (choice === "delete") return <DeleteFile file={file} onClose={onClose} />;
  if (!canRead(file)) return null;
  return <ReadAll file={file} onClose={onClose} onStarted={onChanged} />;
}

function Item({
  icon: Icon,
  name,
  note,
  isDangerous = false,
  onClick,
}: {
  icon: LucideIcon;
  name: string;
  note: string;
  isDangerous?: boolean;
  onClick: () => void;
}) {
  return (
    <Menu.Item
      label={name}
      onClick={onClick}
      className="flex cursor-pointer gap-3 rounded-lg p-2.5 text-[0.9375rem] leading-snug outline-none data-highlighted:bg-muted"
    >
      <Icon aria-hidden="true" className="mt-0.5 size-4 flex-none" />
      <span>
        <span className={isDangerous ? "font-medium text-destructive" : "font-medium"}>{name}</span>
        <span className="block text-[0.8125rem] text-muted-foreground">{note}</span>
      </span>
    </Menu.Item>
  );
}
