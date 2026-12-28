"use client";
// Boîte de réception: list sorted by risk then waiting time, detail with the AI
// analysis, the conversation history and the draft to validate.

import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { useApp } from "@/components/providers";
import { Shell } from "@/components/Shell";
import { ChannelBadge, Loading, Meter, RiskPill, Spinner } from "@/components/ui";
import { api, ApiError, ConversationEntry, downloadPdf, errorMessage, MessageDetail, MessageItem, PdfAttachment } from "@/lib/api";
import { ago, CATEGORY_LABEL, CHANNEL, dateTime, STATUS, VERDICT } from "@/lib/format";

const FILTERS: [string, string][] = [["", "Tous"], ["to_validate", "À valider"], ["high_risk", "Risque élevé"], ["critical", "Critique"]];
const PAGE_SIZE = 20;

function writeUrl(filter: string, id: string | null) {
  const p = new URLSearchParams();
  if (filter) p.set("filter", filter);
  if (id) p.set("id", id);
  const qs = p.toString();
  window.history.replaceState(null, "", `/inbox/${qs ? `?${qs}` : ""}`);
}

export default function InboxPage() {
  // useSearchParams needs a Suspense boundary in a statically exported page
  return (
    <Suspense fallback={<Loading />}>
      <Inbox />
    </Suspense>
  );
}

function Inbox() {
  const { user, version } = useApp();
  const params = useSearchParams();
  const [filter, setFilter] = useState("");
  const [q, setQ] = useState("");
  const [category, setCategory] = useState("");
  const [page, setPage] = useState(1);
  const [list, setList] = useState<{ items: MessageItem[]; total: number } | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [cats, setCats] = useState<{ id: string; label: string; count: number }[]>([]);
  const [initialised, setInitialised] = useState(false);
  const dirty = useRef(false);

  // ?filter= and ?id= come from the menu, the home page and the simulator
  useEffect(() => {
    setFilter(params.get("filter") ?? "");
    const id = params.get("id");
    if (id) setSelected(id);
    setInitialised(true);
  }, [params]);

  const loadList = useCallback(async () => {
    const r = await api.messages({ filter, q, category, page, pageSize: PAGE_SIZE });
    setList(r);
  }, [filter, q, category, page]);

  useEffect(() => {
    if (!user || !initialised) return;
    const t = setTimeout(() => loadList().catch(() => {}), q ? 300 : 0);
    return () => clearTimeout(t);
  }, [user, initialised, loadList, version, q]);

  useEffect(() => {
    if (user) api.categories().then(setCats).catch(() => {});
  }, [user, version]);

  function choose(id: string) {
    if (dirty.current && id !== selected && !confirm("Le brouillon modifié n'est pas enregistré. Continuer ?")) return;
    dirty.current = false;
    setSelected(id);
    writeUrl(filter, id);
  }

  const pages = Math.max(1, Math.ceil((list?.total ?? 0) / PAGE_SIZE));

  return (
    <Shell title="Boîte de validation" sub="Messages triés par risque et ancienneté" workspace>
      <div className="inbox">
        <section className="list" aria-label="Liste des messages">
          <div className="list-tools">
            <input type="search" aria-label="Rechercher un message" placeholder="Rechercher un client ou un message…"
              value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />
            <div className="row inbox-filters">
              {FILTERS.map(([f, label]) => (
                <button key={f} data-f={f} className={`chip ${filter === f ? "active" : ""}`}
                  aria-pressed={filter === f}
                  onClick={() => { setFilter(f); setPage(1); writeUrl(f, selected); }}>{label}</button>
              ))}
            </div>
            <select aria-label="Catégorie" value={category} onChange={(e) => { setCategory(e.target.value); setPage(1); }}>
              <option value="">Toutes catégories</option>
              {cats.map((c) => <option key={c.id} value={c.id}>{c.label} ({c.count})</option>)}
            </select>
          </div>
          {!list ? <Loading /> : list.items.length === 0 ? (
            <div className="empty">Aucun message{filter || q || category ? " pour ce filtre" : ""}.</div>
          ) : list.items.map((m) => (
            <button key={m.id} type="button" data-id={m.id} aria-pressed={m.id === selected}
              className={`item risk-${m.risk.level} ${m.id === selected ? "selected" : ""}`} onClick={() => choose(m.id)}>
              <span className="top">
                <span className="name">{m.contact.name}</span>
                <span className="time">{ago(m.receivedAt)}</span>
              </span>
              <span className="preview">{m.preview}</span>
              <span className="row">
                <ChannelBadge channel={m.channel} />
                <RiskPill level={m.risk.level} />
                <span className="pill">{m.category.label}</span>
                {m.attachmentsCount > 0 && <span className="pill">{m.attachmentsCount} PDF</span>}
                <span className="status">{m.status === "analyzing" && <><Spinner /> </>}{STATUS[m.status]}</span>
              </span>
            </button>
          ))}
          <div className="pager">
            <span className="muted small">{list?.total ?? 0} message{(list?.total ?? 0) > 1 ? "s" : ""}</span>
            <span className="row">
              <button className="btn sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>‹</button>
              <span className="small">{page} / {pages}</span>
              <button className="btn sm" disabled={page >= pages} onClick={() => setPage(page + 1)}>›</button>
            </span>
          </div>
        </section>
        <div className="detail">
          {selected ? (
            <Detail key={selected} id={selected} onChanged={() => loadList().catch(() => {})}
              onDirty={(d) => (dirty.current = d)} />
          ) : (
            <div className="card empty">Sélectionnez un message pour voir l'analyse et le brouillon.</div>
          )}
        </div>
      </div>
    </Shell>
  );
}

function Detail({ id, onChanged, onDirty }: { id: string; onChanged: () => void; onDirty: (d: boolean) => void }) {
  const { version, toast, refreshCounters } = useApp();
  const [d, setD] = useState<MessageDetail | null>(null);
  const [conv, setConv] = useState<ConversationEntry[]>([]);
  const [missing, setMissing] = useState(false);
  const [text, setText] = useState("");
  const [instruction, setInstruction] = useState("");
  const [manual, setManual] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const editing = useRef(false);

  const load = useCallback(async () => {
    try {
      const m = await api.message(id);
      setD(m);
      setMissing(false);
      if (!editing.current) setText(m.draft?.text ?? "");
      api.conversation(id).then(setConv).catch(() => setConv([]));
    } catch (err) {
      // just created: the worker may not have created the row yet
      if (err instanceof ApiError && err.status === 404) setMissing(true);
    }
  }, [id]);

  useEffect(() => { load(); }, [load, version]);

  // While the message is being analysed, check again every 1.5 s (in addition to SSE)
  useEffect(() => {
    if (d && d.status !== "analyzing") return;
    const t = setInterval(load, 1500);
    return () => clearInterval(t);
  }, [d, load]);

  if (!d) return <div className="card">{missing ? <><Spinner /> Réception du message…</> : <Loading />}</div>;

  const a = d.analysis;
  const draft = d.draft;
  const editable = !!draft && ["to_validate", "failed"].includes(d.status) && ["proposed", "edited", "failed"].includes(draft.status ?? "");
  const isDirty = !!draft && text !== draft.text;
  const readyPdf = d.attachments.some((attachment) => attachment.status === "ready");
  const pdfDraftRestricted = d.permissions.pdfDraftRestricted;
  const history = conv.filter((c) => !c.current || conv.length > 1);

  async function act(name: string, fn: () => Promise<void>) {
    setBusy(name);
    try {
      await fn();
      editing.current = false;
      onDirty(false);
      await load();
      onChanged();
      refreshCounters();
    } catch (err) {
      toast(errorMessage(err), "err");
      await load();
    } finally {
      setBusy(null);
    }
  }

  const approve = () => act("approve", async () => {
    if (isDirty && draft) await api.editDraft(draft.id, text);
    const r = await api.approve(draft!.id);
    toast(r.status === "sent" ? `Réponse envoyée sur ${CHANNEL[d.channel]}` : "Échec d'envoi : réessayez", r.status === "sent" ? "ok" : "err");
  });
  const save = () => act("save", async () => { await api.editDraft(draft!.id, text); toast("Brouillon enregistré", "ok"); });
  const reject = () => {
    const reason = prompt("Raison du rejet (elle sert à améliorer les brouillons) :", "Information incorrecte");
    if (reason === null) return;
    act("reject", async () => { await api.reject(draft!.id, reason); toast("Brouillon rejeté : il ne sera pas envoyé"); });
  };
  const regenerate = (usePdfs = false) => {
    if (usePdfs && isDirty && !confirm("Remplacer le brouillon et ses modifications non enregistrées ?")) return;
    return act(usePdfs ? "regen-pdf" : "regen", async () => {
      await api.regenerate(id, instruction, usePdfs);
      setInstruction("");
      toast(usePdfs ? "Brouillon basé sur les PDF généré" : "Nouveau brouillon généré", "ok");
    });
  };
  const sendManual = () => act("manual", async () => { await api.reply(d.id, manual); setManual(""); toast("Réponse envoyée", "ok"); });
  const escalate = () => {
    if (!confirm("Passer ce message en risque critique ? Seul un administrateur pourra le valider.")) return;
    act("escalate", async () => { await api.escalate(d.id); toast("Message transmis à l'administrateur"); });
  };

  return (
    <div className="message-workspace">
      <article className="conversation-pane stack" aria-label="Conversation">
        <div className="card stack conversation-card">
          <div className="row">
            <ChannelBadge channel={d.channel} />
            <strong style={{ fontSize: 16 }}>{d.contact.name}</strong>
            <span className="muted">{d.contact.handle}</span>
            {d.contact.orderRef && <span className="pill">Commande {d.contact.orderRef}</span>}
            <span className="spacer" />
            <span className="muted small">{dateTime(d.receivedAt)}</span>
          </div>
          {d.subject && <div><strong>Objet :</strong> {d.subject}</div>}
          <div className="msg">{d.text}</div>
          {d.attachmentsUnavailable && <div className="muted small">Pièces jointes temporairement indisponibles.</div>}
          {d.attachments.length > 0 && <Attachments files={d.attachments} onChanged={load} />}
          <div className="row">
            <span className="pill">{STATUS[d.status]}</span>
            <span className="muted small">Langue : {d.language}</span>
            <span className="spacer" />
            {a.risk.level !== "critical" && !["sent", "spam"].includes(d.status) && (
              <button className="btn sm" id="escalate" onClick={escalate} disabled={!!busy}>Passer à l'administrateur</button>
            )}
          </div>
        </div>

        {history.length > 1 && (
          <div className="card">
            <h2>Historique de la conversation</h2>
            <div className="timeline">
              {history.map((c) => (
                <div key={c.id} className={`bubble ${c.direction} ${c.current ? "current" : ""}`}>
                  {c.text}
                  <span className="meta">
                    {c.direction === "out" ? "Réponse envoyée" : c.current ? "Ce message" : STATUS[c.status as keyof typeof STATUS] ?? c.status}
                    {" · "}{dateTime(c.at)}
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}
      </article>

      <aside className="review-pane stack" aria-label="Analyse et validation">
        {a.state === "done" && (
          <>
            <div className="analysis">
              <div className="card">
                <h3>Spam (M1)</h3>
                <div className="big">{VERDICT[a.spam.verdict]}</div>
                <div className="muted small">Score {a.spam.score}/100</div>
                <Meter value={a.spam.score} />
              </div>
              <div className="card">
                <h3>Catégorie (M3)</h3>
                <div className="big">{a.category.label}</div>
                <div className="muted small">Confiance {Math.round(a.category.confidence * 100)} %</div>
                <Meter value={a.category.confidence * 100} />
              </div>
              <div className="card">
                <h3>Risque final</h3>
                <div className="big"><RiskPill level={a.risk.level} /> <span className="muted small">{a.risk.score}/100</span></div>
                {a.risk.reasons.length ? (
                  <ul className="reasons">{a.risk.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
                ) : <div className="muted small">Décision du modèle M2</div>}
              </div>
            </div>
            {a.risk.alert && <div className={`banner ${a.risk.level === "critical" ? "critical" : "high"}`}>{a.risk.alert}</div>}
            <div className="muted small">
              Modèle : {a.modelVersion} · risque final = max(modèle, règles dures, niveau de la conversation)
            </div>
          </>
        )}

        {d.status === "analyzing" && (
          <div className="card"><Spinner /> Analyse en cours : tri, risque puis rédaction du brouillon…</div>
        )}

        {d.status === "spam" && (
          <div className="card">
            <div className="banner info">
              Classé {VERDICT[a.spam.verdict]} : aucun brouillon, aucune réponse (règle n°2). Gérez-le dans l'écran Spam.
            </div>
          </div>
        )}

        {d.status === "sent" && (
          <div className="card">
            <div className="banner ok">Réponse envoyée sur {CHANNEL[d.channel]} après validation humaine.</div>
            {draft && <div className="msg" style={{ marginTop: 12 }}>{draft.text}</div>}
          </div>
        )}

        {editable && draft && (
          <div className="card stack">
            <div className="row">
              <h2 style={{ margin: 0 }}>Brouillon proposé par l'IA</h2>
              <span className="pill accent">version {draft.version}</span>
              {draft.status === "edited" && <span className="pill">modifié</span>}
              {d.status === "failed" && <span className="pill bad">échec d'envoi</span>}
            </div>
            <textarea id="draft" aria-label="Brouillon de réponse" value={text} onChange={(e) => { setText(e.target.value); editing.current = true; onDirty(e.target.value !== draft.text); }} />
            <div>
              <h3>Sources utilisées</h3>
              <div className="sources">
                {draft.sources.length ? draft.sources.map((s) => <span key={s} className="source">{s}</span>)
                  : <span className="muted small">Aucune : réponse générique, à compléter si besoin</span>}
              </div>
            </div>
            {draft.commitments.length > 0 && (
              <div><h3>Engagements pris</h3><ul className="reasons">{draft.commitments.map((c) => <li key={c}>{c}</li>)}</ul></div>
            )}
            <div className="row">
              <button className="btn primary" id="approve" disabled={!d.permissions.canApprove || !!busy} onClick={approve}>
                {busy === "approve" ? <Spinner /> : "Approuver et envoyer"}
              </button>
              <button className="btn" id="save" disabled={!isDirty || !!busy} onClick={save}>Enregistrer</button>
              <span className="spacer" />
              <button className="btn danger" id="reject" disabled={!!busy} onClick={reject}>Rejeter</button>
            </div>
            {!d.permissions.canApprove && (
              <div className="banner critical">
                Risque critique : seul un administrateur peut approuver ce brouillon. Vous pouvez le modifier et le laisser à l'administrateur.
              </div>
            )}
            {d.attachments.length === 0 && (
              <div className="row">
                <input type="text" id="instruction" placeholder="Consigne de rédaction"
                  value={instruction} onChange={(e) => setInstruction(e.target.value)} style={{ flex: 1 }} />
                <button className="btn" id="regen" disabled={!!busy} onClick={() => regenerate()}>{busy === "regen" ? <Spinner /> : "Régénérer"}</button>
              </div>
            )}
          </div>
        )}

        {!pdfDraftRestricted && readyPdf && ["to_validate", "failed"].includes(d.status) && (
          <div className="card stack">
            {!draft && <div className="muted small">Aucun brouillon n’a pu être généré à partir du PDF.</div>}
            <div className="row">
              <input type="text" id="pdf-instruction" aria-label="Consigne pour la réponse basée sur le PDF"
                placeholder="Consigne de rédaction" value={instruction}
                onChange={(e) => setInstruction(e.target.value)} style={{ flex: 1 }} />
              <button className="btn" id="regen-pdf" disabled={!!busy} onClick={() => regenerate(true)}>
                {busy === "regen-pdf" ? <Spinner /> : "Rédiger à partir des PDF"}
              </button>
            </div>
          </div>
        )}

        {pdfDraftRestricted && (
          <div className="card"><div className="banner info">La réponse basée sur un PDF est réservée aux administrateurs.</div></div>
        )}

        {!pdfDraftRestricted && !editable && ["to_validate", "rejected", "failed"].includes(d.status) && (
          <div className="card stack">
            <h2 style={{ margin: 0 }}>Réponse manuelle</h2>
            {d.status === "rejected" && (
              <div className="banner info">Brouillon rejeté : il ne sera jamais envoyé. Vous pouvez écrire la réponse vous-même.</div>
            )}
            <textarea id="manual" placeholder="Écrire la réponse…" value={manual} onChange={(e) => setManual(e.target.value)} />
            <div className="row">
              <button className="btn primary" id="send-manual" disabled={!d.permissions.canApprove || !manual.trim() || !!busy} onClick={sendManual}>
                Envoyer
              </button>
              {!d.permissions.canApprove && <span className="muted small">Message critique : réservé à un administrateur.</span>}
            </div>
          </div>
        )}

        <div className="muted small">Catégorie actuelle : {CATEGORY_LABEL[a.category.id] ?? a.category.id} · corrigeable dans l'écran Reclassement.</div>
      </aside>
    </div>
  );
}

const PDF_STATUS: Record<PdfAttachment["status"], string> = {
  pending: "Analyse en attente", ready: "Analyse terminée", blocked: "Fichier bloqué",
  too_large: "Plus de 10 Mo", invalid: "PDF invalide", unreadable: "PDF illisible ou protégé",
  unavailable: "Fichier indisponible dans Gmail",
};

function Attachments({ files, onChanged }: { files: PdfAttachment[]; onChanged: () => Promise<void> }) {
  const { toast } = useApp();
  const [busy, setBusy] = useState<string | null>(null);

  async function act(file: PdfAttachment, confirm: boolean) {
    setBusy(file.id);
    try {
      if (confirm) {
        await api.reviewCandidate(file.id, "confirmed");
        await onChanged();
        toast("CV ajouté aux candidats", "ok");
      } else {
        await downloadPdf(file);
      }
    } catch (error) {
      toast(errorMessage(error), "err");
    } finally {
      setBusy(null);
    }
  }

  return (
    <section aria-label="Pièces jointes" className="stack">
      <h2 style={{ margin: 0 }}>Pièces jointes</h2>
      {files.map((file) => (
        <div key={file.id} className="row">
          <div style={{ flex: "1 1 130px" }}>
            <strong>{file.filename}</strong>
            <div className="muted small">{PDF_STATUS[file.status]}</div>
          </div>
          {file.candidateStatus === "suggested" && <span className="pill warn">CV possible</span>}
          {file.candidateStatus === "confirmed" && <span className="pill ok">CV confirmé</span>}
          {file.status === "ready" && (
            <>
              <button className="btn sm" disabled={busy !== null} onClick={() => void act(file, false)}>Télécharger</button>
              {file.candidateStatus !== "confirmed" && (
                <button className="btn sm" disabled={busy !== null} onClick={() => void act(file, true)}>
                  Ajouter aux candidats
                </button>
              )}
            </>
          )}
        </div>
      ))}
    </section>
  );
}
