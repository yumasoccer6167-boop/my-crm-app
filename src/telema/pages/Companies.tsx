import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { STATUS_CATEGORIES, TEMPERATURES } from "../shared/constants";
import { CompanyTable } from "../components/CompanyTable";
import { IndustryFilter } from "../components/IndustryFlags";
import { SearchSelect } from "../components/SearchSelect";
import { Button, Card, Empty, ErrorBox, inputCls, Loading, selectCls } from "../components/ui";
import { api, downloadFile, unwrap } from "../lib/api";
import { lastOpened, saveListQuery } from "../lib/list-query";
import { useMasters } from "../lib/masters";
import { PREFECTURES } from "../shared/prefectures";
import type { Association, ListType, Tag } from "../types";
import { useApi } from "../lib/useApi";

const FILTER_KEYS = ["q", "source_id", "user", "category", "status_id", "visit_purpose", "industry", "prefecture", "city", "assigned", "list_type", "association", "association_role", "vendor", "phone_duplicate", "has_siblings", "no_contract", "contract_product", "hide_siblings", "temperature", "next_call", "last_call", "last_from", "last_to", "rating_min", "rating_max", "reviews_min", "sort", "order", "page"] as const;

// 口コミ評価の絞り込みの選択肢（0.5刻み）
const RATING_STEPS = [1, 1.5, 2, 2.5, 3, 3.5, 4, 4.5, 5];

const SORT_OPTIONS = [
  { value: "next_call_at:asc", label: "次回架電が近い順" },
  { value: "last_called_at:desc", label: "最終架電が新しい順" },
  { value: "last_called_at:asc", label: "最終架電が古い順" },
  { value: "company_name:asc", label: "会社名順" },
  { value: "temperature:desc", label: "温度感が高い順" },
  { value: "updated_at:desc", label: "更新が新しい順" },
  { value: "google_rating:desc", label: "口コミ評価が高い順" },
  { value: "google_review_count:desc", label: "口コミ数が多い順" },
];

export function Companies() {
  const { statuses, users, associations, listTypes, visitPurposes, me } = useMasters();
  const [params, setParams] = useSearchParams();
  const query = Object.fromEntries(FILTER_KEYS.flatMap((k) => (params.get(k) ? [[k, params.get(k)!]] : []))) as Record<string, string>;
  const [q, setQ] = useState(query.q ?? "");

  // 検索語は入力が止まってから反映
  useEffect(() => {
    const t = setTimeout(() => {
      if ((query.q ?? "") !== q) update({ q: q || undefined });
    }, 300);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q]);

  const key = params.toString();
  // 会社カルテから「← リスト」やメニューで戻ったときに同じ条件で開けるよう、条件が変わるたびに覚える
  useEffect(() => saveListQuery(key), [key]);
  // ページ送り・並び替えでは件数が変わらないので、前回の件数を使い回してサーバーでの全件カウントを省く
  const filterKey = FILTER_KEYS.filter((k) => !["sort", "order", "page"].includes(k)).map((k) => `${k}=${query[k] ?? ""}`).join("&");
  const lastTotal = useRef<{ filterKey: string; total: number } | null>(null);
  const knownTotal = lastTotal.current?.filterKey === filterKey ? lastTotal.current.total : null;
  const { data, error, loading, reload } = useApi(async () => {
    const r = await unwrap(api.companies.$get({ query: knownTotal == null ? query : { ...query, skip_count: "1" } }));
    if (r.total != null) lastTotal.current = { filterKey, total: r.total };
    return r;
  }, [key]);
  const total = data?.total ?? knownTotal;
  // 今の絞り込みを Excel に出力する（ページに関係なく該当の全件）
  const [exporting, setExporting] = useState(false);
  const [exportMsg, setExportMsg] = useState<{ ok: boolean; text: string } | null>(null);
  async function exportExcel() {
    setExporting(true);
    setExportMsg(null);
    try {
      const r = await downloadFile(api.companies.export.$get({ query }), "リスト.xlsx");
      setExportMsg({ ok: true, text: `${r.count != null ? `${r.count.toLocaleString()}件を` : ""}Excelに出力しました（${r.name}）` });
    } catch (e) {
      setExportMsg({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setExporting(false);
    }
  }
  // 会社カルテから戻ったとき、直前に開いていた施設の行までスクロールして目印を付ける（開いた直後の1回だけ）
  const [highlightId] = useState(lastOpened);
  const scrolled = useRef(false);
  useEffect(() => {
    if (scrolled.current || !data || highlightId == null) return;
    scrolled.current = true;
    // PC用の表とスマホ用のカードの両方にあるので、表示されている方へ
    const row = [...document.querySelectorAll<HTMLElement>(`[data-company-id="${highlightId}"]`)].find((el) => el.offsetParent !== null);
    row?.scrollIntoView({ block: "center" });
  }, [data, highlightId]);
  // 一括割当・一括削除用の選択。ページをまたいで保持し、絞り込み条件が変わったら外す
  const canAssign = me.role !== "sales";
  const [selected, setSelected] = useState<Set<number>>(new Set());
  useEffect(() => setSelected(new Set()), [filterKey]);
  const facets = useApi(() => unwrap(api.companies.facets.$get({ query: { prefecture: query.prefecture } })), [query.prefecture ?? ""]);
  const sources = useApi(() => unwrap(api["list-sources"].$get()), []);
  const vendors = useApi(() => unwrap(api.competitors.$get()), []);

  function update(patch: Record<string, string | undefined>) {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(patch)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    if (!("page" in patch)) next.delete("page");
    setParams(next, { replace: true });
  }

  const sel = (k: string) => ({
    value: query[k] ?? "",
    onChange: (e: React.ChangeEvent<HTMLSelectElement>) => update({ [k]: e.target.value || undefined }),
    className: selectCls,
  });

  const page = Number(query.page ?? 1);
  const pages = data && total != null ? Math.max(1, Math.ceil(total / data.per_page)) : 1;
  const activeFilters = FILTER_KEYS.filter((k) => !["sort", "order", "page"].includes(k) && query[k]).length;

  return (
    <div className="space-y-4">
      {/* 区分タブ */}
      <div className="-mx-1 flex gap-1 overflow-x-auto pb-1">
        {[{ value: "", label: "すべて" }, ...STATUS_CATEGORIES].map((c) => (
          <button
            key={c.value}
            type="button"
            onClick={() => update({ category: c.value || undefined, status_id: undefined })}
            className={`whitespace-nowrap rounded-full px-3 py-1 text-sm ${(query.category ?? "") === c.value ? "bg-indigo-600 text-white" : "bg-white text-slate-700 ring-1 ring-slate-200 hover:bg-slate-50"}`}
          >
            {c.label}
          </button>
        ))}
      </div>

      <Card>
        <div className="flex flex-wrap items-center gap-2">
          <input
            type="search"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="会社名・電話番号・担当者・住所で検索"
            className={`${inputCls} min-w-60 flex-1`}
          />
          <select {...sel("source_id")}>
            <option value="">取得元（すべて）</option>
            {sources.data?.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}（{s.company_count}）
              </option>
            ))}
          </select>
          <select {...sel("user")}>
            <option value="">ユーザー／それ以外</option>
            <option value="1">ユーザーのみ</option>
            <option value="0">ユーザー以外</option>
          </select>
          <select {...sel("status_id")}>
            <option value="">架電ステータス</option>
            {statuses
              .filter((s) => s.is_active && (!query.category || s.category === query.category))
              .map((s) => (
                <option key={s.id} value={s.id}>
                  {s.label}
                </option>
              ))}
          </select>
          <select {...sel("visit_purpose")}>
            <option value="">訪問ステータス</option>
            {visitPurposes
              .filter((v) => v.is_active || String(v.id) === query.visit_purpose)
              .map((v) => (
                <option key={v.id} value={v.id}>
                  {v.name}
                </option>
              ))}
            <option value="none">訪問なし（未設定）</option>
          </select>
          <select {...sel("next_call")}>
            <option value="">次回架電</option>
            <option value="today">今日まで</option>
            <option value="overdue">期限超過</option>
            <option value="week">1週間以内</option>
            <option value="none">未設定</option>
          </select>
          {/* 最終架電（最後に架電した日）。期間を指定すると、開始日と終了日の入力欄が出る（片方だけでもよい） */}
          <select
            value={query.last_call ?? ""}
            onChange={(e) => update({ last_call: e.target.value || undefined, last_from: undefined, last_to: undefined })}
            aria-label="最終架電"
            className={selectCls}
          >
            <option value="">最終架電</option>
            <option value="today">今日架電した</option>
            <option value="within7">7日以内に架電した</option>
            <option value="within30">30日以内に架電した</option>
            <option value="over7">最終架電が7日以上前</option>
            <option value="over30">最終架電が30日以上前</option>
            <option value="over90">最終架電が90日以上前</option>
            <option value="never">一度も架電していない</option>
            <option value="range">最終架電の期間を指定</option>
          </select>
          {/* 日付の欄は value で固定しない（固定すると、打っている途中で書き戻されて、日が2桁で入らない） */}
          {query.last_call === "range" && (
            <div className="flex items-center gap-1 text-sm text-slate-600">
              <input type="date" max="9999-12-31" aria-label="最終架電の開始日" defaultValue={query.last_from ?? ""} onChange={(e) => update({ last_from: e.target.value || undefined })} className={selectCls} />
              〜
              <input type="date" max="9999-12-31" aria-label="最終架電の終了日" defaultValue={query.last_to ?? ""} onChange={(e) => update({ last_to: e.target.value || undefined })} className={selectCls} />
            </div>
          )}
          <select {...sel("temperature")}>
            <option value="">温度感</option>
            {TEMPERATURES.map((t) => (
              <option key={t.value} value={t.value}>
                {t.label}
              </option>
            ))}
          </select>
          {/* 口コミ評価は「3.0〜4.0」のように幅で絞れる（下限・上限のどちらかだけでもよい） */}
          <select {...sel("rating_min")} aria-label="口コミ評価の下限">
            <option value="">口コミ評価（下限）</option>
            {RATING_STEPS.map((v) => (
              <option key={v} value={v}>
                ★{v.toFixed(1)}以上
              </option>
            ))}
          </select>
          <select {...sel("rating_max")} aria-label="口コミ評価の上限">
            <option value="">口コミ評価（上限）</option>
            {RATING_STEPS.map((v) => (
              <option key={v} value={v}>
                ★{v.toFixed(1)}以下
              </option>
            ))}
          </select>
          <select {...sel("reviews_min")}>
            <option value="">口コミ数</option>
            <option value="100">100件以上</option>
            <option value="50">50件以上</option>
            <option value="10">10件以上</option>
            <option value="1">1件以上</option>
          </select>
          <select value={query.prefecture ?? ""} onChange={(e) => update({ prefecture: e.target.value || undefined, city: undefined })} className={selectCls}>
            <option value="">都道府県</option>
            {[...(facets.data?.prefectures ?? [])]
              .sort((a, b) => PREFECTURES.indexOf(a.value as never) - PREFECTURES.indexOf(b.value as never))
              .map((f) => (
                <option key={f.value} value={f.value}>
                  {f.value}（{f.n}）
                </option>
              ))}
          </select>
          <select {...sel("city")}>
            <option value="">市区町村</option>
            {facets.data?.cities.map((f) => (
              <option key={f.value} value={f.value}>
                {f.value}（{f.n}）
              </option>
            ))}
          </select>
          <select {...sel("assigned")}>
            <option value="">営業担当</option>
            <option value="me">自分</option>
            <option value="none">未割当</option>
            {users
              .filter((u) => u.is_active)
              .map((u) => (
                <option key={u.id} value={u.id}>
                  {u.name}
                </option>
              ))}
          </select>
          <select {...sel("list_type")}>
            <option value="">リスト種類</option>
            <option value="none">未設定</option>
            {listTypes.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
                {!t.is_active && "（無効）"}
              </option>
            ))}
          </select>
          <SearchSelect
            value={query.association ?? ""}
            onChange={(v) => update({ association: v || undefined })}
            placeholder="加盟協会"
            pinned={[{ value: "", label: "加盟協会（絞り込まない）" }, { value: "none", label: "未設定" }]}
            options={associations.map((a) => ({ value: String(a.id), label: `${a.name}${a.is_active ? "" : "（無効）"}` }))}
          />
          <select {...sel("association_role")}>
            <option value="">協会の役職</option>
            <option value="any">協会会長・協会役員の園</option>
            <option value="chair">協会会長の園</option>
            <option value="officer">協会役員の園</option>
          </select>
          <SearchSelect
            value={query.vendor ?? ""}
            onChange={(v) => update({ vendor: v || undefined })}
            placeholder="現状の制作企業"
            pinned={[{ value: "", label: "現状の制作企業（絞り込まない）" }, { value: "none", label: "未登録" }]}
            options={(vendors.data?.items ?? []).map((k) => ({ value: String(k.id), label: `${k.name}（${k.facility_count}）` }))}
          />
          {/* 一覧に出る目印（「リスト重複」「姉妹園あり」「契約情報未登録」）の施設だけを絞り込む */}
          <select {...sel("phone_duplicate")} aria-label="リスト重複">
            <option value="">リスト重複</option>
            <option value="1">リスト重複のみ</option>
            <option value="0">リスト重複を除く</option>
          </select>
          <select {...sel("has_siblings")} aria-label="姉妹園あり">
            <option value="">姉妹園</option>
            <option value="1">姉妹園ありのみ</option>
            <option value="0">姉妹園なしのみ</option>
          </select>
          <select {...sel("no_contract")} aria-label="契約情報未登録">
            <option value="">契約情報</option>
            <option value="1">契約情報未登録のみ</option>
          </select>
          <select {...sel("contract_product")} aria-label="受注商材">
            <option value="">受注商材</option>
            {facets.data?.products.map((f) => (
              <option key={f.value} value={f.value}>
                {f.value}（{f.n}）
              </option>
            ))}
          </select>
          <label className="flex items-center gap-1.5 whitespace-nowrap rounded-md bg-white px-2.5 py-1.5 text-sm text-slate-700 ring-1 ring-inset ring-slate-300">
            <input type="checkbox" checked={query.hide_siblings === "1"} onChange={(e) => update({ hide_siblings: e.target.checked ? "1" : undefined })} />
            姉妹園を表示しない
          </label>
          <select
            value={`${query.sort ?? "next_call_at"}:${query.order ?? "asc"}`}
            onChange={(e) => {
              const [sort, order] = e.target.value.split(":");
              update({ sort, order });
            }}
            className={selectCls}
          >
            {SORT_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
          {activeFilters > 0 && (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                setQ("");
                setParams(new URLSearchParams(), { replace: true });
              }}
            >
              条件をクリア
            </Button>
          )}
        </div>
        <div className="mt-3 border-t border-slate-100 pt-3">
          <IndustryFilter value={query.industry} options={facets.data?.industries ?? []} onChange={(v) => update({ industry: v })} />
        </div>
      </Card>

      <Card
        title={
          <>
            {total != null ? `${total.toLocaleString()}件` : "…"}
            {loading && data && <span className="ml-2 text-xs font-normal text-slate-400">更新中…</span>}
          </>
        }
        action={
          <div className="flex items-center gap-2">
            {exportMsg && <span className={`text-xs ${exportMsg.ok ? "text-emerald-700" : "text-rose-700"}`} role={exportMsg.ok ? "status" : "alert"}>{exportMsg.text}</span>}
            <Button size="sm" disabled={exporting || !data || data.items.length === 0} onClick={() => void exportExcel()} title="今の絞り込みに合う施設すべて（ページに関係なく）を、法人名・園名・決裁者名・住所・電話番号のExcelファイルにします">
              {exporting ? "出力中…" : "Excelに出力"}
            </Button>
          </div>
        }
      >
        {error ? (
          <ErrorBox message={error} onRetry={reload} />
        ) : !data ? (
          <Loading />
        ) : data.items.length === 0 ? (
          <Empty>条件に合う企業はありません</Empty>
        ) : (
          <>
            {selected.size > 0 && (
              <BulkActionBar
                canAssign={canAssign}
                count={selected.size}
                users={users.filter((u) => u.is_active)}
                associations={associations}
                listTypes={listTypes}
                ids={[...selected]}
                onDone={() => {
                  setSelected(new Set());
                  reload();
                }}
                onClear={() => setSelected(new Set())}
              />
            )}
            <CompanyTable items={data.items} showAssignee selected={selected} onSelectedChange={setSelected} highlightId={highlightId} />
            {pages > 1 && (
              <div className="mt-4 flex items-center justify-center gap-3 text-sm">
                <Button size="sm" disabled={page <= 1} onClick={() => update({ page: String(page - 1) })}>
                  前へ
                </Button>
                <span className="tabular-nums text-slate-600">
                  {page} / {pages}
                </span>
                <Button size="sm" disabled={page >= pages} onClick={() => update({ page: String(page + 1) })}>
                  次へ
                </Button>
              </div>
            )}
          </>
        )}
      </Card>
    </div>
  );
}

type TagMode = "add" | "remove" | "replace";

/**
 * 加盟協会・リスト種類の一括割り振り。付けるものを選び、「追加／外す／これだけにする」のどれで反映するかを選ぶ。
 * 追加・置き換えで選べるのは有効なものだけ。外すときは無効にしたものも選べる
 */
function BulkTagControl({
  label,
  master,
  count,
  disabled,
  apply,
  onError,
  onDone,
}: {
  label: string;
  master: Tag[];
  count: number;
  disabled: boolean;
  apply: (id: number | null, mode: TagMode) => Promise<unknown>;
  onError: (message: string | null) => void;
  onDone: () => void;
}) {
  const [mode, setMode] = useState<TagMode>("add");
  const [target, setTarget] = useState("");
  const [saving, setSaving] = useState(false);
  const options = mode === "remove" ? master : master.filter((t) => t.is_active);
  const modes: { value: TagMode; label: string }[] = [
    { value: "add", label: `${label}を追加` },
    { value: "remove", label: `${label}を外す` },
    { value: "replace", label: `${label}をこれだけにする` },
  ];

  async function run() {
    const id = target === "none" ? null : Number(target);
    const name = master.find((t) => t.id === id)?.name;
    const message =
      id == null
        ? `選択した${count}件の${label}をすべて外します。`
        : mode === "add"
          ? `選択した${count}件に${label}「${name}」を追加します。すでに付いている${label}はそのまま残ります。`
          : mode === "remove"
            ? `選択した${count}件から${label}「${name}」を外します。`
            : `選択した${count}件の${label}を「${name}」だけにします。ほかの${label}は外れます。`;
    if (!confirm(`${message}よろしいですか？`)) return;
    setSaving(true);
    onError(null);
    try {
      await apply(id, mode);
      setTarget("");
      onDone();
    } catch (e) {
      onError(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <span className="mx-1 hidden h-5 w-px bg-indigo-200 sm:inline-block" aria-hidden />
      <select
        value={mode}
        onChange={(e) => {
          setMode(e.target.value as TagMode);
          setTarget("");
        }}
        className={selectCls}
        aria-label={`${label}の操作`}
      >
        {modes.map((m) => (
          <option key={m.value} value={m.value}>
            {m.label}
          </option>
        ))}
      </select>
      {options.length > 10 ? (
        <SearchSelect
          value={target}
          onChange={setTarget}
          placeholder={`${label}を選ぶ`}
          ariaLabel={`割り振る${label}`}
          pinned={mode === "replace" ? [{ value: "none", label: `（${label}をすべて外す）` }] : []}
          options={options.map((t) => ({ value: String(t.id), label: `${t.name}${t.is_active ? "" : "（無効）"}` }))}
        />
      ) : (
        <select value={target} onChange={(e) => setTarget(e.target.value)} className={selectCls} aria-label={`割り振る${label}`}>
          <option value="">{label}を選ぶ</option>
          {options.map((t) => (
            <option key={t.id} value={t.id}>
              {t.name}
              {!t.is_active && "（無効）"}
            </option>
          ))}
          {mode === "replace" && <option value="none">（{label}をすべて外す）</option>}
        </select>
      )}
      <Button variant="primary" size="sm" disabled={!target || saving || disabled} onClick={run}>
        {saving ? "処理中…" : `${label}を一括割当`}
      </Button>
    </>
  );
}

function BulkActionBar({
  canAssign,
  count,
  users,
  associations,
  listTypes,
  ids,
  onDone,
  onClear,
}: {
  canAssign: boolean;
  count: number;
  users: { id: number; name: string }[];
  associations: Association[];
  listTypes: ListType[];
  ids: number[];
  onDone: () => void;
  onClear: () => void;
}) {
  const { statuses } = useMasters();
  const [target, setTarget] = useState("");
  const [statusTarget, setStatusTarget] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function assign() {
    const assigned_user_id = target === "none" ? null : Number(target);
    const label = assigned_user_id == null ? "未割当に戻し" : `${users.find((u) => u.id === assigned_user_id)?.name}さんに割り当て`;
    if (!confirm(`選択した${count}件を${label}ます。よろしいですか？`)) return;
    setSaving(true);
    setError(null);
    try {
      await unwrap(api.companies["bulk-assign"].$post({ json: { company_ids: ids, assigned_user_id } }));
      setTarget("");
      onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  }

  async function changeStatus() {
    const status_id = statusTarget === "none" ? null : Number(statusTarget);
    const label = status_id == null ? "未設定" : `「${statuses.find((s) => s.id === status_id)?.label}」`;
    if (!confirm(`選択した${count}件の架電ステータスを${label}に変更します。よろしいですか？`)) return;
    setSaving(true);
    setError(null);
    try {
      await unwrap(api.companies["bulk-status"].$post({ json: { company_ids: ids, status_id } }));
      setStatusTarget("");
      onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  }

  async function remove() {
    if (!confirm(`選択した${count}件をリストから削除します。架電履歴などの記録は残りますが、一覧には表示されなくなります。よろしいですか？`)) return;
    setSaving(true);
    setError(null);
    try {
      const r = await unwrap(api.companies["bulk-delete"].$post({ json: { company_ids: ids } }));
      if (r.not_found) alert(`${r.deleted}件を削除しました（${r.not_found}件は担当外または削除済みのため削除できませんでした）`);
      onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="mb-3 flex flex-wrap items-center gap-2 rounded-md bg-indigo-50 px-3 py-2 text-sm ring-1 ring-indigo-200">
      <span className="font-medium text-indigo-900">{count}件を選択中</span>
      {canAssign && (
        <>
          {/* 担当者に割り振る前に、リストのステータスをそろえられる */}
          <select value={statusTarget} onChange={(e) => setStatusTarget(e.target.value)} className={selectCls} aria-label="変更するステータス">
            <option value="">架電ステータスを選ぶ</option>
            {statuses
              .filter((s) => s.is_active)
              .map((s) => (
                <option key={s.id} value={s.id}>
                  {s.label}
                </option>
              ))}
            <option value="none">（未設定に戻す）</option>
          </select>
          <Button variant="primary" size="sm" disabled={!statusTarget || saving} onClick={changeStatus}>
            架電ステータス一括変更
          </Button>
          <select value={target} onChange={(e) => setTarget(e.target.value)} className={selectCls}>
            <option value="">営業担当を選ぶ</option>
            {users.map((u) => (
              <option key={u.id} value={u.id}>
                {u.name}
              </option>
            ))}
            <option value="none">（割当を外す）</option>
          </select>
          <Button variant="primary" size="sm" disabled={!target || saving} onClick={assign}>
            {saving ? "処理中…" : "一括割当"}
          </Button>
          <BulkTagControl
            label="リスト種類"
            master={listTypes}
            count={count}
            disabled={saving}
            apply={(id, mode) => unwrap(api.companies["bulk-list-types"].$post({ json: { company_ids: ids, list_type_id: id, mode } }))}
            onError={setError}
            onDone={onDone}
          />
          <BulkTagControl
            label="加盟協会"
            master={associations}
            count={count}
            disabled={saving}
            apply={(id, mode) => unwrap(api.companies["bulk-associations"].$post({ json: { company_ids: ids, association_id: id, mode } }))}
            onError={setError}
            onDone={onDone}
          />
        </>
      )}
      <Button variant="danger" size="sm" disabled={saving} onClick={remove}>
        削除
      </Button>
      <Button variant="ghost" size="sm" onClick={onClear}>
        選択を解除
      </Button>
      {error && <span className="text-rose-700">{error}</span>}
    </div>
  );
}
