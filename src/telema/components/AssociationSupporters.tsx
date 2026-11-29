import { useState } from "react";
import type { AssociationKarte } from "../types";
import { api, unwrap } from "../lib/api";
import { Button, Card, inputCls } from "./ui";

type System = "yes" | "no" | "";
const SYSTEM_LABEL: Record<System, string> = { yes: "有り", no: "無し", "": "未確認" };

/** 協会カルテの賛助会員制度：有無と、有りのときの企業。競合カルテの「賛助会員に入っている協会」と同じ内容（管理者・マネージャーが入力する） */
export function AssociationSupporters({ karte, canEdit, onSaved }: { karte: AssociationKarte; canEdit: boolean; onSaved: () => void }) {
  const [editing, setEditing] = useState(false);
  const [system, setSystem] = useState<System>("");
  const [names, setNames] = useState<string[]>([]);
  const [input, setInput] = useState("");
  const [competitors, setCompetitors] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const supporters = karte.supporters;

  function start() {
    setSystem(karte.association.supporter_system ?? "");
    setNames(supporters.map((s) => s.name));
    setInput("");
    setMessage(null);
    setEditing(true);
    unwrap(api.competitors.$get()).then((r) => setCompetitors(r.items.map((c) => c.name))).catch(() => setCompetitors([]));
  }

  /** 入力欄の内容を企業の一覧に足す（読点・改行で区切ると、まとめて足せる） */
  function withInput(list: string[]) {
    const added = input.split(/[、\n]/).map((v) => v.trim()).filter(Boolean);
    return [...list, ...added.filter((v, i) => !list.includes(v) && added.indexOf(v) === i)];
  }

  async function save() {
    const companies = system === "yes" ? withInput(names) : [];
    if (system !== "yes" && supporters.length > 0 && !confirm(`賛助会員制度を「${SYSTEM_LABEL[system]}」にすると、登録している${supporters.length}社が外れます。よろしいですか？`)) return;
    setSaving(true);
    setMessage(null);
    try {
      await unwrap(api.associations[":id"].supporters.$put({ param: { id: String(karte.association.id) }, json: { supporter_system: system || null, companies } }));
      setEditing(false);
      onSaved();
    } catch (e) {
      setMessage(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  }

  const listId = `supporter-options-${karte.association.id}`;
  return (
    <Card title="賛助会員制度" action={canEdit && !editing && <Button size="sm" onClick={start}>編集</Button>}>
      {editing ? (
        <form
          className="space-y-3 text-sm"
          onSubmit={(e) => {
            e.preventDefault();
            void save();
          }}
        >
          <fieldset className="flex flex-wrap gap-4">
            <legend className="mb-1 text-xs text-slate-500">賛助会員制度の有無</legend>
            {(["yes", "no", ""] as const).map((v) => (
              <label key={v || "unknown"} className="flex items-center gap-1.5">
                <input type="radio" name="supporter-system" checked={system === v} onChange={() => setSystem(v)} />
                {SYSTEM_LABEL[v]}
              </label>
            ))}
          </fieldset>
          {system === "yes" && (
            <div className="space-y-2">
              <div className="text-xs text-slate-500">賛助会員の企業（{names.length}社）</div>
              <ul className="flex flex-wrap gap-1.5">
                {names.map((n) => (
                  <li key={n} className="flex items-center gap-1 rounded-full bg-slate-100 py-0.5 pr-1 pl-2.5 text-slate-800">
                    {n}
                    <button type="button" aria-label={`${n}を外す`} className="rounded-full px-1.5 text-slate-500 hover:bg-slate-200" onClick={() => setNames(names.filter((x) => x !== n))}>
                      ×
                    </button>
                  </li>
                ))}
              </ul>
              <div className="flex gap-2">
                <input
                  className={inputCls}
                  list={listId}
                  value={input}
                  maxLength={200}
                  aria-label="追加する企業名"
                  placeholder="企業名を入力して「追加」（競合企業は一覧から選べます）"
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={(e) => {
                    // 日本語入力の確定の Enter では足さない
                    if (e.key !== "Enter" || e.nativeEvent.isComposing) return;
                    e.preventDefault();
                    setNames(withInput(names));
                    setInput("");
                  }}
                />
                <Button className="shrink-0" onClick={() => { setNames(withInput(names)); setInput(""); }}>
                  追加
                </Button>
              </div>
              <datalist id={listId}>
                {competitors.map((c) => (
                  <option key={c} value={c} />
                ))}
              </datalist>
            </div>
          )}
          {message && <p className="text-xs text-red-600">{message}</p>}
          <div className="flex gap-2">
            <Button type="submit" variant="primary" disabled={saving}>
              {saving ? "保存中…" : "保存"}
            </Button>
            <Button variant="ghost" disabled={saving} onClick={() => setEditing(false)}>
              やめる
            </Button>
          </div>
        </form>
      ) : (
        <div className="space-y-2 text-sm">
          <div>
            <span className="text-xs text-slate-500">賛助会員制度</span>
            <span className={`ml-3 font-medium ${karte.association.supporter_system ? "text-slate-900" : "text-slate-400"}`}>{SYSTEM_LABEL[karte.association.supporter_system ?? ""]}</span>
          </div>
          {karte.association.supporter_system === "yes" &&
            (supporters.length === 0 ? (
              <p className="text-slate-400">企業はまだ登録されていません</p>
            ) : (
              <>
                <div className="text-xs text-slate-500">賛助会員の企業（{supporters.length}社）</div>
                <ul className="flex flex-wrap gap-1.5">
                  {supporters.map((s) => (
                    <li key={s.id} className="flex items-center gap-1.5 rounded-full bg-slate-100 px-2.5 py-0.5 text-slate-800">
                      {s.name}
                      {s.competitor_id != null && <span className="rounded bg-rose-50 px-1 text-[10px] text-rose-700 ring-1 ring-rose-200">競合</span>}
                    </li>
                  ))}
                </ul>
              </>
            ))}
        </div>
      )}
    </Card>
  );
}
