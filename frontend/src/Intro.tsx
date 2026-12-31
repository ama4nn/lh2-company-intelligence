import { Button, Modal } from "@heroui/react";
import {
  BrainCircuit, Briefcase, ChevronRight, Database, GitBranch, Globe, LayoutDashboard, Newspaper,
  Quote, Table2, type LucideIcon,
} from "lucide-react";
import { motion } from "motion/react";
import { Fragment, useState } from "react";

type Part = [icon: LucideIcon, name: string, detail: string];

const STEPS: { title: string; parts: Part[] }[] = [
  { title: "Add a company", parts: [
    [Table2, "Google Sheet", "Type it in a new row"],
    [LayoutDashboard, "This page", "Adds the row for you"],
  ] },
  { title: "Research it", parts: [
    [Globe, "Website", "A real browser, Playwright"],
    [Briefcase, "Job boards", "What they hire for"],
    [Newspaper, "News", "What changed lately"],
    [GitBranch, "GitHub", "What they build"],
  ] },
  { title: "Judge it", parts: [
    [BrainCircuit, "AI scores", "Groq, with Gemini as backup"],
    [Quote, "Code checks", "Quotes must be real, then it sets the verdict"],
  ] },
  { title: "Show the result", parts: [
    [Table2, "Google Sheet", "Verdict, proof, next question"],
    [LayoutDashboard, "This page", "Live progress and details"],
  ] },
];

const SEEN = "intro-seen";

/** Opens by itself on someone's first visit. After that, only with the Architecture button. */
export function useIntro() {
  const [isOpen, setOpen] = useState(() => {
    try { return !localStorage.getItem(SEEN); } catch { return true; }
  });
  return [isOpen, (open: boolean) => {
    setOpen(open);
    if (!open) try { localStorage.setItem(SEEN, "1"); } catch { /* Storage can be switched off. */ }
  }] as const;
}

export function Intro({ isOpen, onOpenChange }: { isOpen: boolean; onOpenChange: (open: boolean) => void }) {
  return (
    <Modal.Backdrop variant="blur" isOpen={isOpen} onOpenChange={onOpenChange}>
      <Modal.Container scroll="inside" className="sm:w-full sm:p-6">
        <Modal.Dialog className="p-5 sm:max-w-5xl sm:p-8">
          <Modal.CloseTrigger />
          <Modal.Header>
            <Modal.Heading className="pr-10 text-2xl font-semibold sm:text-3xl">
              Hello LH2 Team, Amaan here.</Modal.Heading>
            <p className="max-w-2xl text-base leading-relaxed text-muted">
              I built this for the Automation Intern task. Give it a company, and it finds out whether
              LH2 should reach out, with quotes as proof. Here is the whole build in one picture.
            </p>
          </Modal.Header>
          <Modal.Body className="pt-3 text-foreground"><Architecture /></Modal.Body>
          <Modal.Footer>
            <Button slot="close" className="w-full sm:w-auto">Try it</Button>
          </Modal.Footer>
        </Modal.Dialog>
      </Modal.Container>
    </Modal.Backdrop>
  );
}

function Architecture() {
  return (
    <div className="space-y-3">
      <ol className="flex flex-col gap-1 lg:flex-row lg:items-stretch">
        {STEPS.map(({ title, parts }, i) => (
          <Fragment key={title}>
            {i > 0 && <li aria-hidden className="grid shrink-0 place-items-center text-accent">
              <ChevronRight className="size-5 rotate-90 lg:rotate-0" /></li>}
            <motion.li className="flex min-w-0 flex-1 flex-col rounded-2xl bg-surface-secondary p-3"
              initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }}
              transition={{ type: "spring", stiffness: 260, damping: 30, delay: 0.15 + i * 0.12 }}>
              <h3 className="flex items-center gap-2 px-1 pb-3 font-semibold">
                <span className="grid size-6 shrink-0 place-items-center rounded-full bg-accent text-xs text-accent-foreground">{i + 1}</span>
                {title}
              </h3>
              <ul className="grid flex-1 gap-2 sm:max-lg:grid-cols-2">
                {parts.map(([Icon, name, detail]) => (
                  <li key={name} className="flex items-center gap-3 rounded-xl bg-surface px-3 py-2.5">
                    <Icon className="size-5 shrink-0 text-accent" strokeWidth={1.75} aria-hidden />
                    <div className="min-w-0"><p className="text-sm font-medium">{name}</p>
                      <p className="text-xs leading-snug text-muted">{detail}</p></div>
                  </li>
                ))}
              </ul>
            </motion.li>
          </Fragment>
        ))}
      </ol>
      <motion.div className="flex items-center gap-3 rounded-2xl bg-surface-secondary p-4"
        initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }}
        transition={{ type: "spring", stiffness: 260, damping: 30, delay: 0.7 }}>
        <Database className="size-5 shrink-0 text-accent" strokeWidth={1.75} aria-hidden />
        <p className="text-sm"><span className="font-medium">Postgres database</span>
          <span className="text-muted"> saves every step, so a run that stops can continue where it left off.</span></p>
      </motion.div>
      <p className="px-1 text-sm text-muted">
        Built with Python, FastAPI and React, packed with Docker. GitHub Actions tests it and starts
        a run every 6 hours.
      </p>
    </div>
  );
}
