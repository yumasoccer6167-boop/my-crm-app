import { Link } from "react-router";
import type { Sibling } from "../../types";

/** 本部の施設の目印 */
export function HeadquartersBadge({ className = "" }: { className?: string }) {
  return <span className={`inline-flex shrink-0 items-center rounded bg-indigo-50 px-1.5 text-[11px] font-medium text-indigo-700 ring-1 ring-inset ring-indigo-200 ${className}`}>本部</span>;
}

/**
 * カルテ上部の、姉妹園（同じ法人の施設）と、電話番号が同じ施設（リスト重複）の切り替えボタン。いま開いている施設を含め、園名のボタンを並べる。
 * 電話番号が同じだけの施設には「同じ電話番号」の目印を付ける（統合はせず、施設は別々のまま）
 */
export function SiblingTabs({
  current,
  organizationName,
  siblings,
  samePhone = [],
}: {
  current: { id: number; company_name: string; is_user: number; is_headquarters: number };
  organizationName: string | null;
  siblings: Sibling[];
  samePhone?: Sibling[];
}) {
  const siblingIds = new Set(siblings.map((s) => s.id));
  const phoneOnly = samePhone.filter((s) => !siblingIds.has(s.id));      // 姉妹園でもある施設は、姉妹園として1回だけ出す
  if (siblings.length === 0 && phoneOnly.length === 0) return null;
  const phoneIds = new Set(samePhone.map((s) => s.id));
  const all = [{ ...current }, ...siblings, ...phoneOnly].sort((a, b) => a.company_name.localeCompare(b.company_name, "ja"));
  const label = siblings.length === 0 ? "同じ電話番号の施設" : phoneOnly.length === 0 ? (organizationName ? `${organizationName}の施設` : "姉妹園") : `${organizationName ?? "姉妹園"}・同じ電話番号の施設`;
  return (
    <nav aria-label="同じ法人・同じ電話番号の施設" className="flex flex-wrap items-center gap-1.5 rounded-lg bg-white px-3 py-2 ring-1 ring-slate-200">
      <span className="mr-1 text-xs text-slate-500">{label}</span>
      {all.map((s) => {
        const active = s.id === current.id;
        return (
          <Link
            key={s.id}
            to={`/companies/${s.id}`}
            aria-current={active ? "page" : undefined}
            className={`inline-flex items-center gap-1 rounded-full px-3 py-1 text-xs font-medium ring-1 ring-inset ${active ? "bg-slate-800 text-white ring-slate-800" : "bg-white text-slate-700 ring-slate-300 hover:bg-slate-50"}`}
          >
            {s.company_name}
            {!!s.is_headquarters && <span className={`rounded px-1 text-[10px] ${active ? "bg-indigo-300/30 text-indigo-100" : "bg-indigo-50 text-indigo-700"}`}>本部</span>}
            {!!s.is_user && <span className={`rounded px-1 text-[10px] ${active ? "bg-emerald-400/30 text-emerald-100" : "bg-emerald-50 text-emerald-700"}`}>ユーザー</span>}
            {phoneIds.has(s.id) && !siblingIds.has(s.id) && <span className="rounded bg-violet-50 px-1 text-[10px] text-violet-700">同じ電話番号</span>}
          </Link>
        );
      })}
    </nav>
  );
}
