import { Button, Modal } from "@heroui/react";
import { motion } from "motion/react";
import { useState } from "react";

const STEPS = [
  { title: "Add a company", text: "Type a name in the Google Sheet, or on this page.",
    tool: "Google Sheets API",
    why: "Signs in with a service account, which only sees Sheets shared with it." },
  { title: "Research it", text: "Its website, job boards, news and GitHub.",
    tool: "Playwright",
    why: "A real browser, because many websites show no text until their scripts run." },
  { title: "Judge it", text: "AI scores the proof, code checks every quote.",
    tool: "Groq, with Gemini as backup",
    why: "Free and fast. It answers in a fixed format, so code can check every claim." },
  { title: "Show the result", text: "Verdict and next question, in the Sheet and here.",
    tool: "React and HeroUI",
    why: "Ready-made parts for this page left more time for the pipeline." },
];

const BASE = [
  ["Python and FastAPI", "Start runs, answer questions and serve this page. Every request is checked."],
  ["PostgreSQL", "Saves every step, so a stopped run can continue and no company is done twice."],
  ["Docker", "Packs the app and its browser together, so it runs the same everywhere."],
  ["GitHub Actions", "Tests every push, and starts a run every 6 hours with nobody clicking."],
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
        <Modal.Dialog className="p-6 sm:max-w-4xl sm:px-10 sm:py-7">
          <Modal.CloseTrigger />
          <Modal.Header>
            <Modal.Heading className="pr-10 text-3xl font-semibold">
              Hello LH2 Team, Amaan here.</Modal.Heading>
            <p className="max-w-2xl text-[15px] leading-snug text-balance text-muted">
              I built this for the Automation Intern task. Give it a company, and it finds out whether
              LH2 should reach out, with quotes as proof.
            </p>
          </Modal.Header>
          <Modal.Body className="pt-4 text-foreground"><Architecture /></Modal.Body>
          <Modal.Footer>
            <Button slot="close" className="w-full sm:w-auto">Try it</Button>
          </Modal.Footer>
        </Modal.Dialog>
      </Modal.Container>
    </Modal.Backdrop>
  );
}

/** One path from top to bottom. The steps appear in reading order, and the line joins them. */
function Architecture() {
  return (
    <>
      <ol>
        {STEPS.map(({ title, text, tool, why }, i) => (
          <motion.li key={title} className="relative flex gap-4 pb-6 last:pb-0 sm:gap-5 md:pb-3.5"
            initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }}
            transition={{ type: "spring", stiffness: 260, damping: 30, delay: 0.15 + i * 0.18 }}>
            {i < STEPS.length - 1 && <motion.span aria-hidden
              className="absolute top-9 bottom-0 left-[17px] w-0.5 origin-top bg-accent/30"
              initial={{ scaleY: 0 }} animate={{ scaleY: 1 }}
              transition={{ duration: 0.25, delay: 0.3 + i * 0.18 }} />}
            <span className="grid size-9 shrink-0 place-items-center rounded-full bg-accent font-semibold text-accent-foreground">
              {i + 1}</span>
            <div className="grid flex-1 gap-x-10 gap-y-2 md:grid-cols-[1.15fr_1fr]">
              <div>
                <h3 className="text-xl leading-8 font-semibold">{title}</h3>
                <p className="text-[15px] leading-snug">{text}</p>
              </div>
              <p className="text-sm leading-snug text-muted md:pt-1.5">
                <span className="block font-medium text-accent">{tool}</span>{why}</p>
            </div>
          </motion.li>
        ))}
      </ol>
      <motion.section className="mt-5 border-t border-separator pt-4" initial={{ opacity: 0 }}
        animate={{ opacity: 1 }} transition={{ duration: 0.4, delay: 0.95 }}>
        <h3 className="text-sm font-semibold">What holds it together</h3>
        <dl className="mt-2 grid gap-x-6 gap-y-4 sm:grid-cols-2 lg:grid-cols-4">
          {BASE.map(([name, text]) => (
            <div key={name}><dt className="text-sm font-medium">{name}</dt>
              <dd className="mt-0.5 text-[13px] leading-snug text-muted">{text}</dd></div>
          ))}
        </dl>
        <p className="mt-4 text-[13px] leading-snug text-muted">
          <span className="font-medium text-foreground">Left out on purpose:</span> LangChain. The steps
          are always the same, so plain code is easier to test and explain.
          {" "}<span className="font-medium text-foreground">Next:</span> a better news source, a login for
          adding companies, and checking verdicts against labels made by hand.
        </p>
      </motion.section>
      {/* Fades the last visible line while there is more to scroll to. */}
      <div aria-hidden className="pointer-events-none sticky bottom-0 h-6 bg-linear-to-t from-overlay to-transparent" />
    </>
  );
}
