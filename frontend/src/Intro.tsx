import { Button, buttonVariants, Modal } from "@heroui/react";
import { Code, Table2 } from "lucide-react";
import { motion } from "motion/react";
import { useState } from "react";
import type { Status } from "./api";

const STEPS: { title: string; text: string; tools: [name: string, use: string][] }[] = [
  { title: "Add a company", text: "In the Google Sheet, or on this page.", tools: [
    ["FastAPI", "Receives companies added on this page"],
    ["Google Sheets API", "Reads the rows, using a service account"],
    ["Cloud Scheduler", "Checks for new rows every 2 minutes"],
  ] },
  { title: "Research it", text: "Its website, job boards and news.", tools: [
    ["Cloud Run", "Starts a worker for each run"],
    ["Docker", "Packs the worker together with its browser"],
    ["Playwright", "Reads the website in a real browser"],
  ] },
  { title: "Judge it", text: "Fit, confidence and the reasons.", tools: [
    ["Groq", "Scores the evidence with an AI model"],
    ["Gemini", "Takes over when Groq is not available"],
    ["Python", "Checks every quote and sets the verdict"],
  ] },
  { title: "Deliver the result", text: "To the Google Sheet and this page.", tools: [
    ["PostgreSQL", "Saves the evidence, verdict and progress"],
    ["Google Sheets API", "Writes the verdict into the row"],
    ["React", "Shows live progress and the details"],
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

export function Intro({ isOpen, onOpenChange, links }: {
  isOpen: boolean; onOpenChange: (open: boolean) => void; links: Status["links"] | undefined;
}) {
  const shown = ([[Table2, "Google Sheet", links?.sheet], [Code, "GitHub code", links?.code]] as const)
    .filter(([, , url]) => url?.startsWith("https://"));
  return (
    <Modal.Backdrop variant="blur" isOpen={isOpen} onOpenChange={onOpenChange}>
      <Modal.Container scroll="inside" className="sm:w-full sm:p-6">
        <Modal.Dialog className="p-6 sm:max-w-4xl sm:px-10 sm:py-7">
          <Modal.CloseTrigger />
          <Modal.Header>
            <Modal.Heading className="pr-10 text-3xl font-semibold">
              Hi LH2 Team, happy New Year to all of you!</Modal.Heading>
            <p className="max-w-2xl text-[15px] leading-snug text-balance text-muted">
              Amaan here. I built this for the Automation Intern task. Give it a company, and it finds
              out whether LH2 should reach out, with quotes as proof.
            </p>
          </Modal.Header>
          <Modal.Body className="pt-4 text-foreground"><Architecture /></Modal.Body>
          <Modal.Footer className="flex-wrap">
            {shown.length > 0 && <div className="flex gap-2 max-sm:w-full sm:mr-auto">
              {shown.map(([Icon, label, url]) => (
                <a key={label} href={url} target="_blank" rel="noopener noreferrer"
                  className={buttonVariants({ variant: "secondary", className: "max-sm:flex-1" })}>
                  <Icon className="size-4" aria-hidden />{label}</a>
              ))}
            </div>}
            <Button slot="close" className="w-full sm:w-auto">Try it</Button>
          </Modal.Footer>
        </Modal.Dialog>
      </Modal.Container>
    </Modal.Backdrop>
  );
}

/** One path from top to bottom: what happens in each step, and which tool does it. */
function Architecture() {
  return (
    <>
      <ol>
        {STEPS.map(({ title, text, tools }, i) => (
          <motion.li key={title} className="relative flex gap-4 pb-7 last:pb-0 sm:gap-5"
            initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }}
            transition={{ type: "spring", stiffness: 260, damping: 30, delay: 0.15 + i * 0.18 }}>
            {i < STEPS.length - 1 && <motion.span aria-hidden
              className="absolute top-9 bottom-0 left-[17px] w-0.5 origin-top bg-accent/30"
              initial={{ scaleY: 0 }} animate={{ scaleY: 1 }}
              transition={{ duration: 0.25, delay: 0.3 + i * 0.18 }} />}
            <span className="grid size-9 shrink-0 place-items-center rounded-full bg-accent font-semibold text-accent-foreground">
              {i + 1}</span>
            <div className="grid flex-1 gap-x-8 gap-y-3 md:grid-cols-[1fr_1.45fr]">
              <div>
                <h3 className="text-xl leading-9 font-semibold">{title}</h3>
                <p className="text-[15px] leading-snug text-muted">{text}</p>
              </div>
              <dl className="space-y-1.5 text-sm leading-snug md:pt-2">
                {tools.map(([name, use]) => (
                  <div key={name} className="sm:flex sm:gap-3">
                    <dt className="shrink-0 font-medium text-accent sm:w-36">{name}</dt>
                    <dd>{use}</dd>
                  </div>
                ))}
              </dl>
            </div>
          </motion.li>
        ))}
      </ol>
      {/* Fades the last visible line while there is more to scroll to. */}
      <div aria-hidden className="pointer-events-none sticky -bottom-1 h-7 bg-linear-to-t from-overlay to-transparent" />
    </>
  );
}
