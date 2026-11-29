import { useState } from "react";
import type { CompetitorList, Vendor } from "../../types";
import { api, unwrap } from "../../lib/api";
import { Button, ErrorBox, inputCls } from "../ui";

type Draft = { id: number | null; competitor_name: string; service_name: string; memo: string };
const EMPTY: Draft = { id: null, competitor_name: "", service_name: "", memo: "" };
const same = (a: string, b: string) => a.normalize("NFKC").replace(/\s/g, "").toUpperCase() === b.normalize("NFKC").replace(/\s/g, "").toUpperCase();

/** 営業情報の「現状の制作企業」：どの競合企業の、どのサービスが入っているか。未登録の企業・サービスを入れると、競合企業分析にも追加される */
export function VendorRow({ companyId, vendors, editable, onSaved }: { companyId: number; vendors: Vendor[]; editable: boolean; onSaved: () => void }) {
  const [draft, setDraft] = useState<Draft | null>(null);
  const [options, setOptions] = useState<CompetitorList["items"]>([]);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const services = options.find((o) => same(o.name, draft?.competitor_name ?? ""))?.services ?? [];

  function open(d: Draft) {
    setDraft(d);
    setError(null);
    // 候補の読み込みに失敗しても、名前を直接入力して登録できる
    unwrap(api.competitors.$get()).then((r) => setOptions(r.items)).catch(() => setOptions([]));
  }

  async function run(action: () => Promise<unknown>) {
    setSaving(true);
    setError(null);
    try {
      await action();
      setDraft(null);
      onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  }

  function save(d: Draft) {
    if (!d.competitor_name.trim()) return setError("制作企業を入力してください");
    const json = { competitor_name: d.competitor_name.trim(), service_name: d.service_name.trim(), memo: d.memo.trim() };
    void run(() => unwrap(d.id == null ? api.companies[":id"].vendors.$post({ param: { id: String(companyId) }, json }) : api.vendors[":id"].$patch({ param: { id: String(d.id) }, json })));
  }

  function remove(v: Vendor) {
    if (!confirm(`制作企業「${v.competitor_name}${v.service_name ? `／${v.service_name}` : ""}」をこの施設から外しますか？`)) return;
    void run(() => unwrap(api.vendors[":id"].deactivate.$post({ param: { id: String(v.id) } })));
  }

  const listId = `vendor-options-${companyId}`;
  return (
    <div className="contents">
      <dt className="border-t border-slate-100 pt-3 text-xs text-slate-500">現状の制作企業</dt>
      <dd className="min-w-0 border-t border-slate-100 pt-2">
        {vendors.length === 0 && !draft && <div className="pt-0.5 text-slate-300">未登録</div>}
        <ul className="space-y-2">
          {vendors.map((v) => (
            <li key={v.id} className="break-words">
              <div className="font-medium text-slate-800">{v.competitor_name}</div>
              <div className={v.service_name ? "text-slate-700" : "text-slate-400"}>{v.service_name ?? "サービス未入力"}</div>
              {v.memo && <div className="whitespace-pre-wrap text-xs text-slate-500">{v.memo}</div>}
              {editable && !draft && (
                <div className="-ml-2 flex gap-1">
                  <Button size="sm" variant="ghost" onClick={() => open({ id: v.id, competitor_name: v.competitor_name, service_name: v.service_name ?? "", memo: v.memo ?? "" })}>
                    変更
                  </Button>
                  <Button size="sm" variant="ghost" disabled={saving} onClick={() => remove(v)}>
                    外す
                  </Button>
                </div>
              )}
            </li>
          ))}
        </ul>
        {error && <div className="mt-2"><ErrorBox message={error} /></div>}
        {draft ? (
          <form
            className="mt-2 space-y-2 rounded-md bg-slate-50 p-2 ring-1 ring-slate-200"
            onSubmit={(e) => {
              e.preventDefault();
              save(draft);
            }}
          >
            <label className="block">
              <span className="text-xs text-slate-500">制作企業（競合企業）</span>
              <input className={inputCls} list={listId} maxLength={200} value={draft.competitor_name} placeholder="一覧から選ぶか、企業名を入力" onChange={(e) => setDraft({ ...draft, competitor_name: e.target.value })} />
            </label>
            <datalist id={listId}>
              {options.map((o) => (
                <option key={o.id} value={o.name} />
              ))}
            </datalist>
            <label className="block">
              <span className="text-xs text-slate-500">入っているサービス</span>
              <input className={inputCls} list={`${listId}-services`} maxLength={200} value={draft.service_name} placeholder={services.length ? "一覧から選ぶか、入力" : "例：ホームページ制作"} onChange={(e) => setDraft({ ...draft, service_name: e.target.value })} />
            </label>
            <datalist id={`${listId}-services`}>
              {services.map((s) => (
                <option key={s.id} value={s.name} />
              ))}
            </datalist>
            <label className="block">
              <span className="text-xs text-slate-500">メモ（任意。契約時期・月額など）</span>
              <textarea rows={2} className={inputCls} maxLength={1000} value={draft.memo} onChange={(e) => setDraft({ ...draft, memo: e.target.value })} />
            </label>
            <p className="text-[11px] text-slate-400">未登録の企業・サービスは、競合企業分析にも追加されます。</p>
            <div className="flex gap-2">
              <Button size="sm" type="submit" variant="primary" disabled={saving}>
                {saving ? "保存中…" : "保存"}
              </Button>
              <Button size="sm" variant="ghost" disabled={saving} onClick={() => { setDraft(null); setError(null); }}>
                やめる
              </Button>
            </div>
          </form>
        ) : (
          editable && (
            <Button size="sm" className="mt-2" onClick={() => open(EMPTY)}>
              ＋制作企業を追加
            </Button>
          )
        )}
      </dd>
    </div>
  );
}
