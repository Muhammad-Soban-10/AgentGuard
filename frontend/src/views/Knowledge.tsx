import { useState } from "react";
import { apiFetch, describeError } from "../api/client";
import { useResource } from "../api/useResource";
import { useAuth } from "../auth/AuthContext";
import "./Knowledge.css";

interface Doc { id: string; name: string; chunks: number }
interface Result {
  answer: string;
  generated: boolean;
  excluded: number;
  sources: { name: string; chunk: number; passage: string; risk: string }[];
}

export function Knowledge() {
  const { token } = useAuth();
  const library = useResource<Doc[]>("/knowledge/documents");
  const status = useResource<{ model: string; ready: boolean }>("/knowledge/status");
  const [selected, select] = useState("");
  const [busy, setBusy] = useState("");
  const [question, setQuestion] = useState("");
  const [result, show] = useState<Result | null>(null);
  const [error, setError] = useState("");
  const docs = library.data ?? [];
  const online = status.data?.ready;
  const alert = error || library.error || status.error;

  async function run(message: string, work: () => Promise<void>) {
    if (busy || !token) return;
    setBusy(message);
    setError("");
    show(null);
    try { await work(); }
    catch (err) { setError(describeError(err)); status.reload(); }
    finally { setBusy(""); }
  }

  function upload(file: File) {
    void run("Reading document…", async () => {
      if (file.size > 2000000) throw new Error("Choose a document under 2 MB.");
      const response = await fetch("/api/v1/knowledge/documents?name=" + encodeURIComponent(file.name), {
        method: "POST", headers: { Authorization: "Bearer " + token }, body: file,
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error?.message ?? "Could not import document.");
      select(data.id);
      library.reload();
    });
  }

  function remove(doc: Doc) {
    if (!window.confirm("Remove " + doc.name + " and its saved passages?")) return;
    void run("Removing document…", async () => {
      await apiFetch("/knowledge/documents/" + doc.id, { method: "DELETE", token: token! });
      if (selected === doc.id) select("");
      library.reload();
    });
  }

  return (
    <div className="knowledge">
      <div className="kb-head">
        <div><h1>Document Q&amp;A</h1><p>Your files are stored locally. Anyone using this account shares its library.</p></div>
        <button type="button" onClick={status.reload} title="Refresh model status">
          <span className={online ? "kb-ready" : ""}>●</span>{" "}
          {status.loading ? "Checking model…" : online ? status.data?.model + " · Local" : "Model offline · Retry"}
        </button>
      </div>
      {alert && <p role="alert">{alert}</p>}
      <div className="kb-grid">
        <section aria-label="Your documents">
          <h2>Documents <small>{docs.length} / 20</small></h2>
          <label className="kb-upload">Add a document
            <input type="file" accept=".pdf,.txt,.md" disabled={!!busy || docs.length >= 20}
              onChange={e => {
                const file = e.target.files?.[0];
                if (file) upload(file);
                e.target.value = "";
              }} />
            <small>Text PDF, TXT or Markdown · Up to 2 MB</small>
          </label>
          {library.loading && <p>Loading library…</p>}
          {docs.length > 0 && <button className="kb-pick" aria-pressed={!selected} disabled={!!busy}
            onClick={() => { select(""); show(null); }}>All documents</button>}
          {docs.map(doc => <div className="kb-row" key={doc.id}>
            <button className="kb-pick" aria-pressed={selected === doc.id} disabled={!!busy}
              onClick={() => { select(doc.id); show(null); }}>
              {doc.name}<small>{doc.chunks} {doc.chunks === 1 ? "passage" : "passages"}</small>
            </button>
            <button aria-label={"Remove " + doc.name} disabled={!!busy} onClick={() => remove(doc)}>×</button>
          </div>)}
        </section>
        <section aria-label="Ask your documents">
          <h2>Ask your documents</h2>
          <p>{docs.length ? "Search by keyword. Check the source passages before relying on the answer." :
            "Add a file to ask a question. Scanned PDFs need text recognition first."}</p>
          <form onSubmit={e => {
            e.preventDefault();
            void run("Checking passages and generating an answer…", async () => {
              show(await apiFetch<Result>("/knowledge/ask", { token: token!, method: "POST",
                body: { question: question.trim(), document_id: selected || null } }));
            });
          }}>
            <textarea aria-label="Question" rows={3} required value={question} maxLength={500}
              placeholder="What is the refund deadline?" disabled={!!busy}
              onChange={e => { setQuestion(e.target.value); show(null); }} />
            <div className="kb-head">
              <small>{question.length} / 500</small>
              <button className="kb-submit" disabled={!online || !!busy || !docs.length || !question.trim()}>
                Ask model →
              </button>
            </div>
          </form>
          <div role="status">{busy}</div>
          {result && <article aria-live="polite">
            <h3>{result.generated ? "Model answer" : "No matching evidence"}</h3>
            <p className="kb-answer">{result.answer}</p>
            {result.excluded > 0 && <p>{result.excluded} passages excluded by policy.</p>}
            {result.sources.length > 0 && <h3>Evidence sent to the model</h3>}
            {result.sources.map((s, i) => <details key={i} open={i === 0}>
              <summary>[{i + 1}] {s.name} · Passage {s.chunk}</summary>
              <small>Context risk · {s.risk}</small><p>{s.passage}</p>
            </details>)}
          </article>}
        </section>
      </div>
    </div>
  );
}
