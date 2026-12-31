import { Button, Card, Input, Label, Spinner, TextField } from "@heroui/react";
import { ArrowRight } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";

interface Props {
  left: number | undefined;
  onAdd: (name: string, website: string) => Promise<{ key: string; already_listed: boolean }>;
  onKnown: (key: string) => void;
}

export function AddCompany({ left, onAdd, onKnown }: Props) {
  const [name, setName] = useState("");
  const [website, setWebsite] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ text: string; bad: boolean } | null>(null);
  const isFull = left === 0;
  useEffect(() => {
    if (!note || note.bad) return;
    const timer = setTimeout(() => setNote(null), 8000);
    return () => clearTimeout(timer);
  }, [note]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!name.trim() && !website.trim()) {
      setNote({ text: "Please enter a company name", bad: true });
      return;
    }
    setBusy(true);
    setNote(null);
    try {
      const reply = await onAdd(name, website);
      if (reply.already_listed) {
        setNote({ text: "This company is already in the list. Here is what we have.", bad: false });
        onKnown(reply.key);
      } else {
        // Unless the next company was typed meanwhile.
        setName((now) => (now === name ? "" : now));
        setWebsite((now) => (now === website ? "" : now));
        setNote({ text: "Added to the Google Sheet. The research starts by itself.", bad: false });
      }
    } catch (error) {
      setNote({ text: (error as Error).message, bad: true });
    }
    setBusy(false);
  }

  const type = (set: (value: string) => void) => (value: string) => {
    set(value);
    if (note?.bad) setNote(null);
  };

  return (
    <Card className="p-3 sm:p-4">
      <form onSubmit={submit} className="grid items-end gap-3 sm:grid-cols-[1fr_1fr_auto]">
        <TextField value={name} onChange={type(setName)} maxLength={80} variant="secondary" fullWidth>
          <Label>Company</Label>
          <Input placeholder="Stripe" className="h-12 text-base" autoComplete="off" />
        </TextField>
        <TextField value={website} onChange={type(setWebsite)} maxLength={200} variant="secondary" fullWidth>
          <Label>Website (optional)</Label>
          <Input placeholder="stripe.com" className="h-12 text-base" autoComplete="off" inputMode="url" />
        </TextField>
        <Button type="submit" size="lg" className="h-12 px-6" isDisabled={busy || isFull}>
          {busy ? <Spinner size="sm" color="current" /> : null}
          {busy ? "Adding" : "Research it"}
          {busy ? null : <ArrowRight className="size-4" aria-hidden />}
        </Button>
      </form>
      <p role="status" className={`px-1 text-sm ${note?.bad ? "text-danger" : "text-muted"}`}>
        {note?.text ?? (isFull
          ? "Today's limit for added companies is reached. You can still add a row to the Google Sheet."
          : `It is added to the Google Sheet.${left === undefined ? "" : ` ${left} more can be added today.`}`)}
      </p>
    </Card>
  );
}
