import { Card, Chip, Disclosure, Drawer, Skeleton } from "@heroui/react";
import { ExternalLink, Quote } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { api, screenshotSrc, type Company, type Criterion, type Detail } from "./api";
import { Clock } from "./Clock";
import { CONFIDENCE_PARTS, CRITERIA, percent, ROUTES, SIDES, SIGNAL_STATUS, SIGNALS, STATES, VERDICTS } from "./words";

const host = (url: string) => { try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return url; } };

/** Links come from scraped pages, so only normal web addresses become clickable. */
function Source({ url }: { url: string }) {
  if (!/^https?:\/\//.test(url)) return <>{url}</>;
  return <a href={url} target="_blank" rel="noopener noreferrer"
    className="inline-flex items-center gap-1 text-accent hover:underline">{host(url)}<ExternalLink className="size-3" aria-hidden /></a>;
}

interface Props { name: string | null; company: Company | undefined; onClose: () => void }

export function DetailDrawer({ name, company, onClose }: Props) {
  const [loaded, setLoaded] = useState<{ id: string; detail?: Detail; error?: string }>({ id: "" });
  const id = company?.verdict ? `${company.key} ${company.updated_at}` : "";
  useEffect(() => {
    if (!id || !company || loaded.id === id) return;
    let current = true;
    api<Detail>(`/companies/${encodeURIComponent(company.key)}`)
      .then((detail) => current && setLoaded({ id, detail }))
      .catch((error) => current && setLoaded({ id, error: error.message }));
    return () => { current = false; };
  }, [id]);
  const detail = loaded.id === id ? loaded.detail : undefined;

  return (
    <Drawer.Backdrop isOpen={name !== null} onOpenChange={(open) => !open && onClose()}>
      <Drawer.Content placement="right">
        <Drawer.Dialog className="w-full sm:max-w-xl">
          <Drawer.CloseTrigger />
          <Drawer.Header>
            <Drawer.Heading className="pr-10 text-2xl font-semibold wrap-anywhere">{company?.name ?? name}</Drawer.Heading>
            {company && !company.key.startsWith("name:") && <p className="text-sm"><Source url={`https://${company.key}`} /></p>}
          </Drawer.Header>
          <Drawer.Body className="space-y-7 pb-10 text-[15px] leading-relaxed text-foreground">
            {!company ? <p>This company is no longer in the Google Sheet. Its saved research is reused if you add it again.</p> : <>
              {company.state !== "done" && <Unfinished company={company} />}
              {id && !detail && (loaded.id === id && loaded.error
                ? <p className="text-danger">{loaded.error}. Close this and open it again to retry.</p>
                : <div className="space-y-3"><Skeleton className="h-24 rounded-2xl" /><Skeleton className="h-40 rounded-2xl" /></div>)}
              {detail && <Result detail={detail} earlier={company.state !== "done"} sheetSays={company.sheet_verdict} />}
            </>}
          </Drawer.Body>
        </Drawer.Dialog>
      </Drawer.Content>
    </Drawer.Backdrop>
  );
}

function Unfinished({ company: c }: { company: Company }) {
  const look = STATES[c.state as keyof typeof STATES];
  return (
    <Card variant="secondary" className="p-5">
      <p className="flex items-center gap-3"><Chip color={look.color} variant="soft">{look.label}</Chip>
        {c.state === "in_progress" && <span className="text-muted"><Clock key={c.key} seconds={c.elapsed_seconds ?? 0} /></span>}</p>
      <p>{c.note || (c.state === "in_progress" ? "The live card shows each step. The result appears here when it is ready."
        : "It is in line and starts by itself. A company usually takes 1–2 minutes.")}</p>
    </Card>
  );
}

function Result({ detail: d, earlier, sheetSays }: { detail: Detail; earlier: boolean; sheetSays: string | null }) {
  const verdict = VERDICTS[d.verdict];
  const best = d.best_side ? d.sides[d.best_side] : undefined;
  const proof = [...(best?.criteria ?? [])].filter((c) => c.citations.length).sort((a, b) => b.score - a.score)[0];
  return (
    <>
      {earlier && <p className="text-sm text-muted">Below is the earlier result, until the new one is ready.</p>}
      <section>
        <Chip color={verdict.color} variant="soft" size="lg">{verdict.label}</Chip>
        <p className="mt-3 text-3xl font-semibold tracking-tight">{verdict.action}</p>
        {d.verdict !== "insufficient_evidence" && <p className="mt-1 text-muted">{ROUTES[d.route]}</p>}
        {sheetSays !== null && <p className="mt-2 text-sm text-warning-soft-foreground">
          Someone changed the verdict in the Sheet to “{sheetSays.replaceAll("_", " ") || "empty"}”. This page shows the app's own verdict and its proof.</p>}
      </section>
      <section className="grid grid-cols-2 gap-3">
        <Fact label="Score" value={`${Math.round(d.score)}`} hint="out of 100" />
        <Fact label="Confidence" value={percent(d.confidence)} hint={d.confidence_details?.label ?? ""} />
      </section>
      <Block title="Why"><p>{d.reasoning}</p>
        {d.cap_reason && <p className="mt-2 text-sm text-muted">{d.cap_reason.replaceAll("_", " ")}</p>}</Block>
      {proof && <Block title="Strongest proof">
        <Card variant="secondary" className="p-5"><Quote className="size-5 text-accent" aria-hidden />
          <blockquote className="wrap-anywhere">“{proof.citations[0].quote}”</blockquote>
          <p className="text-sm text-muted">Quoted word for word from <Source url={proof.citations[0].url} /></p></Card></Block>}
      <Block title="Ask them next"><p>{d.follow_up_question}</p></Block>
      {d.screenshot && <Block title="What our browser saw">
        <img src={screenshotSrc(d.domain, d.screenshot)} alt={`Page on ${d.domain}`} loading="lazy"
          className="w-full rounded-2xl border border-border" /></Block>}
      <div className="space-y-2">
        <More title="How it was scored">
          {Object.entries(d.sides).map(([side, data]) => (
            <section key={side} className="mb-6 last:mb-0">
              <h4 className="font-medium">{SIDES[side]}: {Math.round(data.total)} of 100</h4>
              <ul>{data.criteria.map((c) => <Row key={c.name} criterion={c} />)}</ul>
            </section>
          ))}
        </More>
        <More title="Sources checked">
          <ul className="space-y-2">{d.signals.map((s) => <li key={s.kind} className="flex justify-between gap-4">
            <span>{SIGNALS[s.kind] ?? s.kind}</span>
            <span className="text-right text-muted">{SIGNAL_STATUS[s.status]}{s.status === "ok" ? `, ${s.snippets} findings` : s.error ? ` (${s.error})` : ""}</span></li>)}</ul>
          {d.website_source && <p className="mt-3 text-sm text-muted">We found the website ourselves: {d.website_source}.</p>}
        </More>
        {d.confidence_details && <More title="How confidence was calculated">
          <ul className="space-y-2">{Object.entries(d.confidence_details.parts).map(([k, v]) =>
            <li key={k} className="flex justify-between gap-4"><span>{CONFIDENCE_PARTS[k] ?? k}</span><span className="tabular-nums text-muted">{percent(v)}</span></li>)}
            {d.confidence_details.limits.map((l) => <li key={l} className="text-sm text-muted">Limited because {l}</li>)}</ul>
        </More>}
      </div>
    </>
  );
}

const Fact = ({ label, value, hint }: { label: string; value: string; hint: string }) => (
  <Card variant="secondary" className="gap-0 p-5"><span className="text-sm text-muted">{label}</span>
    <span className="text-3xl font-semibold tabular-nums">{value} <span className="text-sm font-normal text-muted">{hint}</span></span></Card>
);
const Block = ({ title, children }: { title: string; children: ReactNode }) => (
  <section><h3 className="mb-2 text-lg font-semibold">{title}</h3>{children}</section>
);
const More = ({ title, children }: { title: string; children: ReactNode }) => (
  <Disclosure className="rounded-2xl bg-surface-secondary px-5">
    <Disclosure.Heading><Disclosure.Trigger className="flex w-full items-center justify-between py-4 font-medium">
      {title}<Disclosure.Indicator /></Disclosure.Trigger></Disclosure.Heading>
    <Disclosure.Content><Disclosure.Body className="pb-5">{children}</Disclosure.Body></Disclosure.Content>
  </Disclosure>
);

function Row({ criterion: c }: { criterion: Criterion }) {
  return (
    <li className="border-b border-separator py-3 last:border-0">
      <p className="flex justify-between gap-4"><span>{CRITERIA[c.name] ?? c.name}</span>
        <span className="tabular-nums text-muted" title={c.meaning}>{c.score} of 3</span></p>
      <p className="text-sm text-muted">{c.reason}</p>
      {c.citations.map((q) => <p key={q.quote} className="mt-1 text-sm wrap-anywhere">“{q.quote}” <Source url={q.url} /></p>)}
    </li>
  );
}
