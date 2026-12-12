import { Crown } from "lucide-react";
import { Link } from "react-router";
import type { CompanyListItem } from "../types";
import { fmtShort, isOverdue } from "../lib/format";
import { StatusBadge, Temperature } from "./ui";

/** 協会会長（担当者に協会会長がいる施設）の目印。王冠マーク */
export function ChairCrown() {
  return (
    <span className="ml-1.5 inline-flex shrink-0 items-center align-middle text-amber-500" title="協会会長" role="img" aria-label="協会会長">
      <Crown className="h-4 w-4" aria-hidden />
    </span>
  );
}

/** 協会役員（担当者に協会役員がいる施設）の目印。銀の王冠マーク */
export function OfficerCrown() {
  return (
    <span className="ml-1.5 inline-flex shrink-0 items-center align-middle text-slate-400" title="協会役員" role="img" aria-label="協会役員">
      <Crown className="h-4 w-4" aria-hidden />
    </span>
  );
}

/** 訪問ステータス（一番新しい訪問記録の訪問の内容）。架電のステータスとは別に出す */
export function VisitStatusBadge({ name }: { name: string | null }) {
  if (!name) return <span className="text-slate-300">—</span>;
  return <span className="whitespace-nowrap rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-800 ring-1 ring-inset ring-emerald-200">{name}</span>;
}

/** 電話番号が同じ施設がほかにある目印（統合はしない。カルテ上部のボタンで切り替えられる） */
export function PhoneDuplicateBadge({ className = "ml-1.5" }: { className?: string }) {
  return <span title="電話番号が同じ施設が、ほかにもあります（カルテの上部で切り替えられます）" className={`${className} whitespace-nowrap rounded bg-violet-50 px-1.5 align-middle text-[11px] font-medium text-violet-700 ring-1 ring-inset ring-violet-200`}>リスト重複</span>;
}

/** 同じ法人（会社）にほかの施設がある目印（姉妹園。カルテ上部のボタンで切り替えられる） */
export function SiblingsBadge({ className = "ml-1.5" }: { className?: string }) {
  return <span title="同じ法人に、ほかの施設（姉妹園）があります（カルテの上部で切り替えられます）" className={`${className} whitespace-nowrap rounded bg-sky-50 px-1.5 align-middle text-[11px] font-medium text-sky-700 ring-1 ring-inset ring-sky-200`}>姉妹園あり</span>;
}

/** ユーザーなのに契約情報がまだ登録されていない施設の目印 */
function NoContractBadge() {
  return <span className="ml-1.5 whitespace-nowrap rounded bg-amber-50 px-1.5 align-middle text-[11px] font-medium text-amber-800 ring-1 ring-inset ring-amber-300">契約情報未登録</span>;
}

export function Rating({ rating, count }: { rating: number | null; count: number | null }) {
  if (rating == null && !count) return <span className="text-slate-300">—</span>;
  return (
    <span className="whitespace-nowrap tabular-nums">
      <span className="text-amber-500">★</span>
      <span className="font-medium text-slate-800">{rating?.toFixed(1) ?? "—"}</span>
      <span className="ml-0.5 text-xs text-slate-500">({(count ?? 0).toLocaleString()})</span>
    </span>
  );
}

/**
 * リスト種類のチップ。名前が長くても列が潰れないよう、折り返して並べる。
 * 加盟協会は1施設に何件も付いて行が縦に伸びるので、一覧には出さない（絞り込み・一括割り振りと、施設詳細の基本情報で扱う）
 */
function ListTypeChips({ names }: { names: string[] }) {
  if (names.length === 0) return <span className="text-slate-300">—</span>;
  return (
    <span className="flex flex-wrap gap-1">
      {names.map((n) => (
        <span key={n} className="break-words rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] text-emerald-800 ring-1 ring-inset ring-emerald-200">
          {n}
        </span>
      ))}
    </span>
  );
}

function NextCall({ iso }: { iso: string | null }) {
  return <span className={isOverdue(iso) ? "font-semibold text-rose-600" : "text-slate-700"}>{fmtShort(iso)}</span>;
}

/** PCはテーブル、スマホはカード */
export function CompanyTable({
  items,
  showAssignee = true,
  selected,
  onSelectedChange,
  highlightId,
}: {
  items: CompanyListItem[];
  showAssignee?: boolean;
  /** 目印を付ける行（リストに戻ったときの、直前に開いていた施設） */
  highlightId?: number | null;
  /** 渡すと行の選択チェックボックスを出す */
  selected?: Set<number>;
  onSelectedChange?: (next: Set<number>) => void;
}) {
  const selectable = !!selected && !!onSelectedChange;
  const allChecked = selectable && items.length > 0 && items.every((c) => selected.has(c.id));
  const toggle = (id: number) => {
    const next = new Set(selected);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    onSelectedChange!(next);
  };
  const toggleAll = () => {
    const next = new Set(selected);
    for (const c of items) {
      if (allChecked) next.delete(c.id);
      else next.add(c.id);
    }
    onSelectedChange!(next);
  };
  return (
    <>
      <div className="hidden overflow-x-auto md:block">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-slate-200 text-left text-xs text-slate-500">
              {selectable && (
                <th className="w-8 py-2 pr-2">
                  <input type="checkbox" checked={allChecked} onChange={toggleAll} aria-label="このページをすべて選択" />
                </th>
              )}
              <th className="py-2 pr-3 font-medium">会社・施設</th>
              <th className="px-3 py-2 font-medium">電話</th>
              <th className="px-3 py-2 font-medium">架電ステータス</th>
              <th className="px-3 py-2 font-medium">訪問ステータス</th>
              <th className="px-3 py-2 text-center font-medium">温度</th>
              <th className="px-3 py-2 font-medium">口コミ</th>
              <th className="px-3 py-2 font-medium">担当者</th>
              <th className="px-3 py-2 font-medium">リスト種類</th>
              <th className="px-3 py-2 font-medium">次回架電</th>
              <th className="px-3 py-2 font-medium">最終架電</th>
              {showAssignee && <th className="px-3 py-2 font-medium">営業</th>}
            </tr>
          </thead>
          <tbody>
            {items.map((c) => (
              <tr
                key={c.id}
                data-company-id={c.id}
                className={`border-b border-slate-100 hover:bg-slate-50 ${selected?.has(c.id) ? "bg-indigo-50" : c.id === highlightId ? "bg-amber-50 shadow-[inset_3px_0_0_#f59e0b]" : ""}`}
              >
                {selectable && (
                  <td className="py-2 pr-2">
                    <input type="checkbox" checked={selected.has(c.id)} onChange={() => toggle(c.id)} aria-label={`${c.company_name}を選択`} />
                  </td>
                )}
                <td className="max-w-72 py-2 pr-3">
                  <div className="flex items-center">
                    <Link to={`/companies/${c.id}`} className="truncate font-medium text-indigo-700 hover:underline">
                      {c.company_name}
                    </Link>
                    {c.has_association_chair && <ChairCrown />}{c.has_association_officer && <OfficerCrown />}
                    {!!c.is_user && <span className="ml-1.5 rounded bg-emerald-50 px-1.5 align-middle text-[11px] font-medium text-emerald-700 ring-1 ring-inset ring-emerald-200">ユーザー</span>}
                {!!c.is_user && c.contract_count === 0 && <NoContractBadge />}
                {c.has_siblings && <SiblingsBadge />}
                {c.phone_duplicate && <PhoneDuplicateBadge />}
                  </div>
                  <div className="truncate text-xs text-slate-500">
                    {[c.city, c.industry, c.organization_name].filter(Boolean).join(" · ")}
                  </div>
                </td>
                <td className="whitespace-nowrap px-3 py-2">
                  {c.phone ? (
                    <a href={`tel:${c.phone}`} className="tabular-nums text-slate-700 hover:underline">
                      {c.phone}
                    </a>
                  ) : (
                    <span className="text-slate-400">—</span>
                  )}
                </td>
                <td className="px-3 py-2">
                  <StatusBadge label={c.status_label} category={c.status_category} />
                </td>
                <td className="px-3 py-2">
                  <VisitStatusBadge name={c.visit_purpose_name} />
                </td>
                <td className="px-3 py-2 text-center">
                  <Temperature value={c.temperature} />
                </td>
                <td className="px-3 py-2">
                  <Rating rating={c.google_rating} count={c.google_review_count} />
                </td>
                <td className="max-w-32 truncate px-3 py-2 text-slate-700">{c.contact_name ?? <span className="text-slate-400">—</span>}</td>
                <td className="min-w-24 max-w-40 px-3 py-2">
                  <ListTypeChips names={c.list_types} />
                </td>
                <td className="whitespace-nowrap px-3 py-2 tabular-nums">
                  <NextCall iso={c.next_call_at} />
                </td>
                <td className="whitespace-nowrap px-3 py-2 tabular-nums text-slate-500">
                  {fmtShort(c.last_called_at)}
                  {c.call_count > 0 && <span className="ml-1 text-xs text-slate-400">({c.call_count}回)</span>}
                </td>
                {showAssignee && <td className="whitespace-nowrap px-3 py-2 text-slate-600">{c.assigned_user_name ?? "—"}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <ul className="divide-y divide-slate-100 md:hidden">
        {items.map((c) => (
          <li key={c.id} data-company-id={c.id} className={`py-3 ${c.id === highlightId ? "-mx-2 rounded-md bg-amber-50 px-2 shadow-[inset_3px_0_0_#f59e0b]" : ""}`}>
            <div className="flex items-start justify-between gap-2">
              <label className="flex items-start gap-2">
                {selectable && (
                  <input type="checkbox" className="mt-1" checked={selected.has(c.id)} onChange={() => toggle(c.id)} aria-label={`${c.company_name}を選択`} />
                )}
                <Link to={`/companies/${c.id}`} className="font-medium text-indigo-700">
                  {c.company_name}
                </Link>
                {c.has_association_chair && <ChairCrown />}
                {c.has_association_officer && <OfficerCrown />}
                {!!c.is_user && <span className="ml-1.5 rounded bg-emerald-50 px-1.5 align-middle text-[11px] font-medium text-emerald-700 ring-1 ring-inset ring-emerald-200">ユーザー</span>}
                {!!c.is_user && c.contract_count === 0 && <NoContractBadge />}
                {c.has_siblings && <SiblingsBadge />}
                {c.phone_duplicate && <PhoneDuplicateBadge />}
              </label>
              <span className="flex shrink-0 items-center gap-1">
                <StatusBadge label={c.status_label} category={c.status_category} />
                {c.visit_purpose_name && <VisitStatusBadge name={c.visit_purpose_name} />}
              </span>
            </div>
            <div className="mt-0.5 flex items-center gap-2 text-xs text-slate-500">
              <span>{[c.city, c.industry].filter(Boolean).join(" · ")}</span>
              {c.google_rating != null && <Rating rating={c.google_rating} count={c.google_review_count} />}
            </div>
            {c.list_types.length > 0 && (
              <div className="mt-1">
                <ListTypeChips names={c.list_types} />
              </div>
            )}
            <div className="mt-1.5 flex items-center justify-between text-sm">
              {c.phone ? (
                <a href={`tel:${c.phone}`} className="tabular-nums text-slate-700 underline">
                  {c.phone}
                </a>
              ) : (
                <span />
              )}
              <span className="text-xs">
                次回 <NextCall iso={c.next_call_at} />
              </span>
            </div>
          </li>
        ))}
      </ul>
    </>
  );
}
