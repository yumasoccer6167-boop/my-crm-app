import { useState } from "react";
import type { CompetitorInput } from "../types";
import { useMasters } from "../lib/masters";
import { SearchSelect } from "./SearchSelect";
import { Button, inputCls } from "./ui";

export type CompetitorDraft = {
  name: string;
  representative_name: string;
  website_url: string;
  services: { key: number; id?: number; name: string }[];
  association_ids: number[];
};
export const EMPTY_COMPETITOR: CompetitorDraft = { name: "", representative_name: "", website_url: "", services: [], association_ids: [] };

/** 競合カルテの入力欄（作成・編集で共通）：企業名・代表者名・HP・商材・賛助会員に入っている協会 */
export function CompetitorForm({ initial, submitLabel, onSubmit, onCancel }: { initial: CompetitorDraft; submitLabel: string; onSubmit: (input: Required<CompetitorInput>) => Promise<void>; onCancel: () => void }) {
  const { me, associations } = useMasters();
  // 賛助会員は協会カルテの項目なので、管理者・マネージャーが入力する
  const canEditMemberships = me.role === "admin" || me.role === "manager";
  const [draft, setDraft] = useState<CompetitorDraft>(() => (initial.services.length ? initial : { ...initial, services: [{ key: 0, name: "" }] }));
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const names = new Map(associations.map((a) => [a.id, a.name]));
  const nextKey = Math.max(0, ...draft.services.map((s) => s.key)) + 1;

  async function submit() {
    if (!draft.name.trim()) return setMessage("企業名を入力してください");
    setSaving(true);
    setMessage(null);
    try {
      await onSubmit({
        name: draft.name.trim(),
        representative_name: draft.representative_name.trim(),
        website_url: draft.website_url.trim(),
        services: draft.services.filter((s) => s.name.trim()).map((s) => ({ ...(s.id == null ? {} : { id: s.id }), name: s.name.trim() })),
        association_ids: draft.association_ids,
      });
    } catch (e) {
      setMessage(e instanceof Error ? e.message : String(e));
      setSaving(false);
    }
  }

  return (
    <form
      className="space-y-3 text-sm"
      onSubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="block">
          <span className="text-xs text-slate-500">企業名（必須）</span>
          <input className={inputCls} value={draft.name} maxLength={200} onChange={(e) => setDraft({ ...draft, name: e.target.value })} placeholder="例：株式会社○○" />
        </label>
        <label className="block">
          <span className="text-xs text-slate-500">代表者名</span>
          <input className={inputCls} value={draft.representative_name} maxLength={200} onChange={(e) => setDraft({ ...draft, representative_name: e.target.value })} />
        </label>
        <label className="block sm:col-span-2">
          <span className="text-xs text-slate-500">HP（URLを貼り付け）</span>
          <input type="url" className={inputCls} value={draft.website_url} maxLength={500} onChange={(e) => setDraft({ ...draft, website_url: e.target.value })} placeholder="https://" />
        </label>
      </div>
      <div>
        <div className="mb-1 text-xs text-slate-500">商材</div>
        <div className="space-y-1.5">
          {draft.services.map((s, i) => (
            <div key={s.key} className="flex gap-2">
              <input className={inputCls} value={s.name} maxLength={200} aria-label={`商材 ${i + 1}`} placeholder="例：ホームページ制作" onChange={(e) => setDraft({ ...draft, services: draft.services.map((x) => (x.key === s.key ? { ...x, name: e.target.value } : x)) })} />
              <Button variant="ghost" className="shrink-0" aria-label={`商材 ${i + 1} を外す`} onClick={() => setDraft({ ...draft, services: draft.services.filter((x) => x.key !== s.key) })}>
                ×
              </Button>
            </div>
          ))}
        </div>
        <Button size="sm" className="mt-1.5" onClick={() => setDraft({ ...draft, services: [...draft.services, { key: nextKey, name: "" }] })}>
          ＋商材を追加
        </Button>
      </div>
      <div>
        <div className="mb-1 text-xs text-slate-500">賛助会員に入っている協会</div>
        {draft.association_ids.length > 0 && (
          <ul className="mb-1.5 flex flex-wrap gap-1.5">
            {draft.association_ids.map((id) => (
              <li key={id} className="flex items-center gap-1 rounded-full bg-emerald-50 py-0.5 pr-1 pl-2.5 text-emerald-800 ring-1 ring-emerald-200">
                {names.get(id) ?? `協会 ${id}`}
                {canEditMemberships && (
                  <button type="button" aria-label={`${names.get(id) ?? id}を外す`} className="rounded-full px-1.5 hover:bg-emerald-100" onClick={() => setDraft({ ...draft, association_ids: draft.association_ids.filter((x) => x !== id) })}>
                    ×
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
        {canEditMemberships ? (
          <SearchSelect
            value=""
            onChange={(v) => v && setDraft({ ...draft, association_ids: [...draft.association_ids, Number(v)] })}
            options={associations.filter((a) => a.is_active && !draft.association_ids.includes(a.id)).map((a) => ({ value: String(a.id), label: a.name }))}
            placeholder="協会を追加"
          />
        ) : (
          <p className="text-xs text-slate-400">賛助会員の入会協会は、管理者・マネージャーが入力します。</p>
        )}
      </div>
      {message && <p className="text-xs text-red-600">{message}</p>}
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={saving}>
          {saving ? "保存中…" : submitLabel}
        </Button>
        <Button variant="ghost" disabled={saving} onClick={onCancel}>
          やめる
        </Button>
      </div>
    </form>
  );
}
