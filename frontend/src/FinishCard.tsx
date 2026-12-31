import { Button, Card, Chip, CloseButton } from "@heroui/react";
import { Check, TriangleAlert } from "lucide-react";
import { motion } from "motion/react";
import type { Company } from "./api";
import { outcome } from "./words";

/** Takes the place of the live card when a run that someone watched is over. */
export function FinishCard({ companies, onOpen, onClose }: {
  companies: Company[]; onOpen: (c: Company) => void; onClose: () => void;
}) {
  const done = companies.filter((c) => c.state === "done").length;
  const [first] = companies;
  const title = companies.length === 1
    ? (done ? `${first.name} is done` : `${first.name} could not be finished`)
    : done === companies.length ? `${done} companies are done`
    : done ? `${done} of ${companies.length} companies are done` : "No company could be finished";
  return (
    <Card className="relative items-center gap-5 p-8 text-center sm:p-10" aria-label="Run finished">
      <CloseButton className="absolute top-5 right-5" onPress={onClose} aria-label="Close" />
      <motion.span className={`grid size-14 place-items-center rounded-full ${
        done ? "bg-success text-white" : "bg-warning text-warning-foreground"}`}
        initial={{ scale: 0 }} animate={{ scale: 1 }}
        transition={{ type: "spring", stiffness: 300, damping: 18, delay: 0.1 }}>
        {done ? <Check className="size-7" strokeWidth={2.5} aria-hidden />
          : <TriangleAlert className="size-7" strokeWidth={2} aria-hidden />}
      </motion.span>
      <h2 className="text-2xl font-semibold sm:text-3xl" role="status">
        {title}
      </h2>
      {companies.length === 1 && !done && <p className="max-w-md text-balance text-muted">{first.note}</p>}
      <ul className="w-full max-w-md space-y-2">
        {companies.slice(0, 5).map((c) => (
          <li key={c.key} className="flex items-center justify-between gap-3 rounded-2xl bg-surface-secondary py-2.5 pr-2.5 pl-4 text-left">
            <span className="min-w-0 font-medium wrap-anywhere">{c.name}</span>
            <span className="flex shrink-0 items-center gap-2">
              <Chip color={outcome(c).color} variant="soft">{outcome(c).label}</Chip>
              <Button size="sm" onPress={() => onOpen(c)}>See why</Button>
            </span>
          </li>
        ))}
      </ul>
      {companies.length > 5 && <p className="text-sm text-muted">The others are in the list below.</p>}
    </Card>
  );
}
