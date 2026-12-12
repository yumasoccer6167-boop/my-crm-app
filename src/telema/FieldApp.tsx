import { useEffect, useRef, useState } from "react";
import type { RecallItem, RecallRange } from "./types";
import { api, unwrap } from "./lib/api";
import { fmtShort } from "./lib/format";
import { MastersProvider, useMasters } from "./lib/masters";
import { markScheduleDone } from "./lib/schedule";
import { useApi } from "./lib/useApi";

const RANGES: { value: RecallRange; label: string; count: "total" | "overdue" | "today" | "tomorrow" }[] = [
  { value: "overdue", label: "期限超過", count: "overdue" },
  { value: "today", label: "今日", count: "today" },
  { value: "tomorrow", label: "明日", count: "tomorrow" },
  { value: "all", label: "すべて", count: "total" },
];

/** 出先モードの中身：自分の再コールだけを、スマホで見やすいカードで並べる。電話はワンタップ、終わったら「対応済み」 */
function FieldRecalls({ onOpenCompany }: { onOpenCompany: (companyId: number) => void }) {
  const { me } = useMasters();
  const [range, setRange] = useState<RecallRange>("all");
  const [busyId, setBusyId] = useState<number | null>(null);
  const [armedId, setArmedId] = useState<number | null>(null); // 「対応済み」を1回押した施設（もう一度押すと確定）
  const [message, setMessage] = useState<string | null>(null);
  const armTimer = useRef<number | undefined>(undefined);
  const { data, error, loading, reload } = useApi(() => unwrap(api.recalls.$get({ query: { range, user_id: String(me.id) } })), [range, me.id]);

  // 画面に戻ったとき・カルテなどで保存したとき・1分ごとに読み直す
  useEffect(() => {
    const again = () => void reload();
    const onVisible = () => { if (document.visibilityState === "visible") again(); };
    const timer = window.setInterval(again, 60000);
    window.addEventListener("telema:changed", again);
    window.addEventListener("focus", again);
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("telema:changed", again);
      window.removeEventListener("focus", again);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [reload]);
  useEffect(() => () => window.clearTimeout(armTimer.current), []);

  async function done(item: RecallItem) {
    // 押し間違いを防ぐため、1回目は確認の表示にして、3秒以内にもう一度押したら確定する
    if (armedId !== item.id) {
      setArmedId(item.id);
      window.clearTimeout(armTimer.current);
      armTimer.current = window.setTimeout(() => setArmedId(null), 3000);
      return;
    }
    window.clearTimeout(armTimer.current);
    setArmedId(null);
    setBusyId(item.id);
    setMessage(null);
    try {
      const r = await markScheduleDone([{ kind: "recall", id: item.id }]);
      if (r.skipped > 0) setMessage("担当外などのため、対応済みにできませんでした");
      await reload();
    } catch (e) {
      setMessage(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-4 gap-2">
        {RANGES.map((r) => {
          const n = data?.counts[r.count];
          const active = range === r.value;
          const alert = r.value === "overdue" && !!n;
          return (
            <button
              key={r.value}
              type="button"
              onClick={() => setRange(r.value)}
              aria-pressed={active}
              className={`rounded-xl px-1 py-2 text-center ring-1 ring-inset ${active ? (alert ? "bg-rose-50 ring-rose-400" : "bg-indigo-50 ring-indigo-400") : "bg-white ring-slate-200"}`}
            >
              <div className="text-[11px] font-medium text-slate-500">{r.label}</div>
              <div className={`text-2xl font-bold tabular-nums leading-tight ${alert ? "text-rose-600" : "text-slate-900"}`}>{n ?? "—"}</div>
            </button>
          );
        })}
      </div>

      {message && <div className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900 ring-1 ring-amber-200">{message}</div>}

      {error ? (
        <div className="rounded-lg bg-rose-50 px-3 py-3 text-sm text-rose-800 ring-1 ring-rose-200">
          読み込めませんでした（{error}）
          <button type="button" onClick={() => void reload()} className="ml-2 font-semibold underline">もう一度読み込む</button>
        </div>
      ) : loading && !data ? (
        <div className="py-12 text-center text-sm text-slate-400">読み込み中…</div>
      ) : !data || data.items.length === 0 ? (
        <div className="py-12 text-center text-sm text-slate-400">該当する再コールはありません</div>
      ) : (
        <ul className="space-y-3">
          {data.items.map((i) => (
            <li key={i.id} className={`rounded-2xl bg-white p-4 shadow-sm ring-1 ring-slate-200 border-l-4 ${i.overdue ? "border-l-rose-500" : "border-l-indigo-400"}`}>
              <div className="flex items-center gap-2">
                <span className={`text-base font-bold tabular-nums ${i.overdue ? "text-rose-600" : "text-slate-900"}`}>{fmtShort(i.at)}</span>
                {i.overdue && <span className="rounded bg-rose-50 px-1.5 text-xs font-semibold text-rose-700 ring-1 ring-inset ring-rose-200">期限超過</span>}
              </div>
              <div className="mt-1 text-lg font-semibold leading-snug text-slate-900">{i.company_name}</div>
              {(i.status_label || i.contact_name) && (
                <div className="mt-0.5 text-sm text-slate-500">{[i.status_label, i.contact_name && `先方：${i.contact_name}`].filter(Boolean).join(" ・ ")}</div>
              )}
              {i.next_action && <div className="mt-2 rounded-lg bg-slate-50 px-3 py-2 text-sm text-slate-700">{i.next_action}</div>}
              <div className="mt-3 grid grid-cols-[1fr_auto] gap-2">
                {i.phone ? (
                  <a href={`tel:${i.phone}`} className="flex h-12 items-center justify-center gap-2 rounded-xl bg-emerald-600 px-3 text-base font-semibold text-white active:bg-emerald-700">
                    <span aria-hidden>📞</span>
                    <span className="whitespace-nowrap tabular-nums">{i.phone}</span>
                  </a>
                ) : (
                  <div className="flex h-12 items-center justify-center rounded-xl bg-slate-100 text-sm text-slate-400">電話番号なし</div>
                )}
                <button
                  type="button"
                  disabled={busyId === i.id}
                  onClick={() => void done(i)}
                  className={`h-12 min-w-[7.5rem] whitespace-nowrap rounded-xl px-3 text-sm font-semibold ring-1 ring-inset disabled:opacity-50 ${armedId === i.id ? "bg-indigo-600 text-white ring-indigo-600" : "bg-white text-slate-700 ring-slate-300 active:bg-slate-50"}`}
                >
                  {armedId === i.id ? "もう一度押す" : "対応済み"}
                </button>
              </div>
              <button type="button" onClick={() => onOpenCompany(i.id)} className="mt-2 w-full py-1.5 text-center text-sm font-medium text-indigo-700">
                カルテを開く ›
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** CRM本体（src/App.jsx）の「出先モード」の中身 */
export default function FieldApp({ onOpenCompany = () => {} }: { onOpenCompany?: (companyId: number) => void }) {
  return (
    <MastersProvider>
      <FieldRecalls onOpenCompany={onOpenCompany} />
    </MastersProvider>
  );
}
