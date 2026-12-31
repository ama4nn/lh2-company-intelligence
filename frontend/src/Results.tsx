import { Avatar, Card, Chip, Skeleton } from "@heroui/react";
import { ChevronRight } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import type { Company } from "./api";
import { outcome, ROUTES } from "./words";

const spring = { type: "spring", stiffness: 380, damping: 36 } as const;

export function Results({ companies, onOpen }: { companies: Company[] | undefined; onOpen: (c: Company) => void }) {
  if (!companies) {
    return <Card className="gap-4 p-6">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-12 rounded-xl" />)}</Card>;
  }
  if (!companies.length) {
    return <Card className="items-center p-12 text-center text-muted">
      No companies yet. Add one above, or add a row to the Google Sheet.</Card>;
  }
  return (
    <Card className="gap-0 overflow-hidden p-0">
      <ul>
        <AnimatePresence initial={false}>
          {companies.map((c) => (
            <motion.li key={c.key} layout="position" transition={spring}
              initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}
              className="border-b border-separator last:border-0">
              <button type="button" onClick={() => onOpen(c)}
                className="grid w-full cursor-pointer grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-x-4 gap-y-1 px-5 py-4 text-left transition-colors hover:bg-surface-secondary focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent md:grid-cols-[auto_minmax(0,1.1fr)_minmax(0,1.6fr)_4rem_auto]">
                <Avatar className="size-10"><Avatar.Fallback>{[...c.name][0]?.toUpperCase()}</Avatar.Fallback></Avatar>
                <span className="min-w-0">
                  <span className="block truncate font-medium">{c.name}</span>
                  {!c.key.startsWith("name:") && <span className="block truncate text-sm text-muted">{c.key}</span>}
                </span>
                <Outcome company={c} />
                <span className="hidden text-right text-lg font-medium tabular-nums md:block">
                  {c.state === "done" && c.score !== null ? Math.round(c.score) : ""}
                </span>
                <ChevronRight className="col-start-3 row-start-1 size-4 text-muted md:col-start-auto md:row-start-auto" aria-hidden />
              </button>
            </motion.li>
          ))}
        </AnimatePresence>
      </ul>
    </Card>
  );
}

function Outcome({ company: c }: { company: Company }) {
  const look = outcome(c);
  const text = c.state !== "done" ? c.note
    : c.sheet_verdict !== null ? `The Sheet says: ${c.sheet_verdict.replaceAll("_", " ")}`
      : c.route && c.verdict !== "insufficient_evidence" ? ROUTES[c.route] : "";
  return (
    <span className="col-start-2 min-w-0 md:col-start-auto">
      <Chip color={look.color} variant="soft">{look.label}</Chip>
      {text && <span className="mt-1 line-clamp-2 text-sm text-muted">{text}</span>}
    </span>
  );
}
