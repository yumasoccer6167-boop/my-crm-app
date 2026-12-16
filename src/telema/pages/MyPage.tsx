import { Fragment, useEffect, useState, type ReactNode } from "react";
import type { MyAnalysis, MyListStatus, MyPageData, MyPageMetric, MyPagePlan, MyPagePlanKey, MyPageProgress, MyPageRowKey } from "../types";
import { api, unwrap } from "../lib/api";
import { fmtP, pToYen, yenToP } from "../lib/points";
import { useApi } from "../lib/useApi";
import { Donut, HBars, topSlices } from "../components/charts";
import { MyRules } from "./MyRules";
import { Button, Card, Empty, ErrorBox, inputCls, Loading } from "../components/ui";

const num = (n: number) => n.toLocaleString();
const dec = (n: number | null | undefined, unit: string) => (n == null ? "—" : `${n.toLocaleString(undefined, { maximumFractionDigits: 1 })}${unit}`);
/** 割合（0〜1）を％で出す。商談件数が0で出せないときは null が来るので「—」 */
const pctOf = (r: number | null | undefined) => (r == null ? "—" : `${(r * 100).toLocaleString(undefined, { maximumFractionDigits: 1 })}%`);
const mmdd = (iso: string) => `${Number(iso.slice(5, 7))}/${Number(iso.slice(8, 10))}`;

/** 指標ごとの名前と数の出し方（粗利は円で持っていて、1万円＝1P で出す） */
const METRICS: { key: MyPageMetric; label: string; fmt: (n: number) => string }[] = [
  { key: "gross_profit", label: "粗利", fmt: (n) => fmtP(n) },
  { key: "units", label: "台数", fmt: (n) => `${num(n)}台` },
  { key: "deals", label: "商談数", fmt: (n) => `${num(n)}件` },
  { key: "first_visits", label: "初回訪問件数", fmt: (n) => `${num(n)}件` },
  { key: "scheduled", label: "時間設定件数", fmt: (n) => `${num(n)}件` },
  { key: "scheduling", label: "スケジューリング数", fmt: (n) => `${num(n)}件` },
];

/** マイページ：「数字の自己認識」「自己分析」「リスト状況」「マイルール」。hiddenFeatures に "my_rules" があれば、マイルールは出さない（非表示項目に入れてある） */
export function MyPage({ hiddenFeatures = [] }: { hiddenFeatures?: string[] }) {
  const [page, setPage] = useState<"numbers" | "analysis" | "lists" | "rules">("numbers");
  const pages = (
    [
      ["numbers", "数字の自己認識"],
      ["analysis", "自己分析"],
      ["lists", "リスト状況"],
      ["rules", "マイルール"],
    ] as const
  ).filter(([k]) => !(k === "rules" && hiddenFeatures.includes("my_rules")));
  const current = pages.some(([k]) => k === page) ? page : "numbers";
  return (
    <div className="space-y-4">
      <div role="tablist" aria-label="マイページの表示" className="inline-flex rounded-lg bg-slate-100 p-0.5 text-sm">
        {pages.map(([k, label]) => (
          <button
            key={k}
            role="tab"
            aria-selected={current === k}
            onClick={() => setPage(k)}
            className={`rounded-md px-4 py-1.5 font-medium ${current === k ? "bg-white text-indigo-700 shadow-sm" : "text-slate-600 hover:text-slate-900"}`}
          >
            {label}
          </button>
        ))}
      </div>
      {current === "numbers" ? <Numbers /> : current === "analysis" ? <Analysis /> : current === "lists" ? <ListStatus /> : <MyRules />}
    </div>
  );
}

// ---------- 1ページ：数字の自己認識 ----------
function Numbers() {
  const { data, error, loading, reload } = useApi(() => unwrap(api.mypage.$get()), []);
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!data || (loading && !data)) return <Loading />;
  return (
    <div className="space-y-4">
      <p className="text-xs text-slate-500">
        {mmdd(data.today)} の数字（営業成績ダッシュボードと同じ数え方です）。目標は、数値分析・営業成績の「月間目標」で設定します。
      </p>
      <Shortage data={data} />
      <ProgressCard title={`週間目標に対する達成率（${mmdd(data.week.from)}〜${mmdd(data.week.to)}）`} note="週間の目標は、月間目標 × その週の稼働日数 ÷ その月の稼働日数です。" personal={data.week.personal} team={data.week.team} teamName={data.team_name} teamSize={data.team_size} />
      <ProgressCard title={`月間目標に対する達成率（${Number(data.month.month.slice(5))}月）`} note="実績は今日までの数です。" personal={data.month.personal} team={data.month.team} teamName={data.team_name} teamSize={data.team_size} />
      <NextWeekPlan data={data} onSaved={reload} />
    </div>
  );
}

/** ① 不足数：今月のコミット（＝月間目標）に対する、今月・今週・今日の不足 */
const SHORT_ROWS: MyPageMetric[] = ["gross_profit", "units", "deals", "scheduled", "first_visits", "scheduling"];

function Shortage({ data }: { data: MyPageData }) {
  const metric = (k: MyPageMetric) => METRICS.find((m) => m.key === k)!;
  const shortCell = (short: number, fmt: (n: number) => string, sub: string) => (
    <td className="px-3 py-2 text-right">
      <div className={`text-base font-semibold tabular-nums ${short > 0 ? "text-rose-700" : "text-emerald-700"}`}>{short > 0 ? fmt(short) : "達成"}</div>
      <div className="whitespace-nowrap text-[11px] text-slate-400">{sub}</div>
    </td>
  );
  return (
    <Card title="① 不足数（今月のコミットに対して）">
      <p className="mb-3 text-xs text-slate-500">
        今月のコミット＝月間目標です。今月は「月間目標 − 今月の実績」、今週は「週間目標 − 今週の実績」、今日は「（月間目標 − 今日より前の実績）÷ 今日以降の残り稼働日（{data.workdays_left}日
        {data.today_workday ? "、今日を含む" : "。今日は稼働日ではありません"}）− 今日の実績」で出しています。
      </p>
      <div className="overflow-x-auto rounded-md ring-1 ring-slate-200">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-xs text-slate-600">
            <tr>
              <th className="px-3 py-2 text-left font-medium">項目</th>
              <th className="whitespace-nowrap px-3 py-2 text-right font-medium">今月のコミット</th>
              <th className="whitespace-nowrap px-3 py-2 text-right font-medium">今月の不足</th>
              <th className="whitespace-nowrap px-3 py-2 text-right font-medium">今週の不足</th>
              <th className="whitespace-nowrap px-3 py-2 text-right font-medium">今日の不足</th>
            </tr>
          </thead>
          <tbody>
            {SHORT_ROWS.map((k) => {
              const m = metric(k);
              const v = data.shortage[k];
              return (
                <tr key={k} className="border-t border-slate-100">
                  <td className="whitespace-nowrap px-3 py-2">{m.label}</td>
                  {v ? (
                    <>
                      <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">{m.fmt(v.month.target)}</td>
                      {shortCell(v.month.short, m.fmt, `実績 ${m.fmt(v.month.actual)}`)}
                      {shortCell(v.week.short, m.fmt, `目標 ${m.fmt(v.week.target)} ／ 実績 ${m.fmt(v.week.actual)}`)}
                      {shortCell(v.today.short, m.fmt, `必要 ${m.fmt(v.today.need)} ／ 実績 ${m.fmt(v.today.done)}`)}
                    </>
                  ) : (
                    <td colSpan={4} className="px-3 py-2 text-slate-400">
                      月間目標が未設定です
                    </td>
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

/** ③④ 目標に対する達成率と残数。マネージャー以上は、チームと個人をそれぞれ表示 */
function ProgressCard({
  title,
  note,
  personal,
  team,
  teamName,
  teamSize,
  actualLabel,
  editor,
  footer,
}: {
  title: string;
  note: string;
  personal: MyPageProgress;
  team?: MyPageProgress;
  teamName: string | null;
  teamSize: number | null;
  actualLabel?: string;
  editor?: (key: MyPageRowKey) => ReactNode;
  footer?: ReactNode;
}) {
  return (
    <Card title={title}>
      <p className="mb-3 text-xs text-slate-500">{note}</p>
      <div className={team ? "grid gap-6 xl:grid-cols-2" : ""}>
        {team && <ProgressTable heading={`チーム（${teamName}・${teamSize}人）`} progress={team} actualLabel={actualLabel} />}
        <ProgressTable heading={team ? "個人（自分）" : undefined} progress={personal} actualLabel={actualLabel} editor={editor} />
      </div>
      {footer}
    </Card>
  );
}

const PLAN_KEYS: MyPagePlanKey[] = ["gross_profit", "units"];

/** 翌週の予定：実績の表と同じ形で、実績の代わりに予定を入れる（自分の分）。チームは全員の予定の合計。達成率・残数は、翌週の週間目標に対する予定の割合 */
function NextWeekPlan({ data, onSaved }: { data: MyPageData; onSaved: () => void }) {
  const nw = data.next_week;
  const init = (p: MyPagePlan): Record<MyPagePlanKey, string> =>
    Object.fromEntries(PLAN_KEYS.map((k) => [k, k === "gross_profit" ? yenToP(p[k]) : p[k] == null ? "" : String(p[k])])) as Record<MyPagePlanKey, string>;
  const [draft, setDraft] = useState(() => init(nw.plan));
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ text: string; ok: boolean } | null>(null);
  useEffect(() => {
    if (!message?.ok) return;
    const t = setTimeout(() => setMessage(null), 2500);
    return () => clearTimeout(t);
  }, [message]);

  const count = (v: string) => (v.trim() === "" ? null : Math.max(0, Math.round(Number(v) || 0)));
  const value = (k: MyPagePlanKey) => (k === "gross_profit" ? pToYen(draft[k]) : count(draft[k]));
  // 入力中の予定を、その場で達成率・残数に反映する
  const live: MyPageProgress = {
    ...nw.personal,
    ...Object.fromEntries(PLAN_KEYS.map((k) => [k, { target: nw.personal[k].target, actual: value(k) ?? 0 }])),
  };
  // 粗利・台数だけ入力欄。そのほかの件数は、カレンダーから自動で数えた予定をそのまま出す
  const editor = (k: MyPageRowKey) =>
    k !== "gross_profit" && k !== "units" ? null : (
    <input
      type="number"
      min={0}
      step={k === "gross_profit" ? "any" : 1}
      inputMode={k === "gross_profit" ? "decimal" : "numeric"}
      aria-label="予定"
      value={draft[k]}
      onChange={(e) => setDraft({ ...draft, [k]: e.target.value })}
      placeholder="0"
      className={`${inputCls} w-24 text-right`}
    />
    );

  async function save() {
    setSaving(true);
    setMessage(null);
    try {
      await unwrap(api.mypage["next-week"].$put({ json: Object.fromEntries(PLAN_KEYS.map((k) => [k, value(k)])) as MyPagePlan }));
      setMessage({ text: "保存しました", ok: true });
      onSaved();
    } catch (e) {
      setMessage({ text: e instanceof Error ? e.message : String(e), ok: false });
    } finally {
      setSaving(false);
    }
  }

  return (
    <ProgressCard
      title={`翌週の予定（${mmdd(nw.from)}〜${mmdd(nw.to)}）`}
      note="実績の代わりに、翌週の予定を出します。件数はカレンダーの翌週の予定から自動で数えます（初回訪問件数・スケジューリング数＝初回訪問予定、商談数＝営業予定、時間設定件数＝営業予定のうち時間設定の架電から、初回訪問時間設定件数＝営業予定のうち初回訪問の営業時間設定から）。粗利・台数はカレンダーに情報がないため、個人の表に入力します。目標は翌週の週間目標です。チームは、チーム全員の合計です。"
      personal={live}
      team={nw.team}
      teamName={data.team_name}
      teamSize={data.team_size}
      actualLabel="予定"
      editor={editor}
      footer={
        <div className="mt-3 flex items-center gap-3">
          <Button variant="primary" onClick={save} disabled={saving}>
            {saving ? "保存中…" : "予定を保存"}
          </Button>
          {message && <span className={`text-sm ${message.ok ? "text-emerald-700" : "text-rose-700"}`}>{message.text}</span>}
        </div>
      }
    />
  );
}

function ProgressTable({ heading, progress, actualLabel = "実績", editor }: { heading?: string; progress: MyPageProgress; actualLabel?: string; editor?: (key: MyPageRowKey) => ReactNode }) {
  // 初回訪問時間設定件数は時間設定件数（テレアポから）とは別の項目。時間設定昇華率 = 初回訪問時間設定件数 ÷ 初回訪問件数
  const firstScheduled = progress.scheduled_first;
  const firstVisits = progress.first_visits.actual;
  const conversion = firstVisits > 0 ? (firstScheduled / firstVisits) * 100 : null;
  return (
    <div>
      {heading && <h3 className="mb-2 text-sm font-medium text-slate-700">{heading}</h3>}
      <div className="overflow-x-auto rounded-md ring-1 ring-slate-200">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-xs text-slate-600">
            <tr>
              <th className="px-3 py-2 text-left font-medium">項目</th>
              <th className="px-3 py-2 text-right font-medium">目標</th>
              <th className="whitespace-nowrap px-3 py-2 text-right font-medium">{actualLabel}</th>
              <th className="px-3 py-2 text-left font-medium">達成率</th>
              <th className="px-3 py-2 text-right font-medium">残数</th>
            </tr>
          </thead>
          <tbody>
            {METRICS.map((m) => {
              const { target, actual } = progress[m.key];
              const rate = target > 0 ? (actual / target) * 100 : null;
              return (
                <Fragment key={m.key}>
                <tr className="border-t border-slate-100">
                  <td className="whitespace-nowrap px-3 py-2" title={m.key === "scheduled" ? "テレアポからの時間設定（架電の結果が時間設定）" : undefined}>
                    {m.label}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">{target > 0 ? m.fmt(target) : <span className="text-slate-400">未設定</span>}</td>
                  <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">{editor?.(m.key) ?? m.fmt(actual)}</td>
                  <td className="min-w-32 px-3 py-2">
                    {rate == null ? (
                      <span className="text-slate-400">—</span>
                    ) : (
                      <div className="flex items-center gap-2">
                        <div className="h-2 flex-1 overflow-hidden rounded-full bg-slate-100">
                          <div className={`h-full ${rate >= 100 ? "bg-emerald-500" : "bg-indigo-500"}`} style={{ width: `${Math.min(100, rate)}%` }} />
                        </div>
                        <span className="w-14 text-right text-xs tabular-nums text-slate-700">{rate.toFixed(1)}%</span>
                      </div>
                    )}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">{target > 0 ? m.fmt(Math.max(0, target - actual)) : <span className="text-slate-400">—</span>}</td>
                </tr>
                {m.key === "first_visits" && (
                  <>
                    <tr className="border-t border-slate-100">
                      <td className="whitespace-nowrap px-3 py-2" title="初回訪問の結果が「営業時間設定」の訪問記録">初回訪問時間設定件数</td>
                      <td className="whitespace-nowrap px-3 py-2 text-right text-slate-400">—</td>
                      <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">{editor?.("scheduled_first") ?? `${num(firstScheduled)}件`}</td>
                      <td className="px-3 py-2 text-slate-400">—</td>
                      <td className="whitespace-nowrap px-3 py-2 text-right text-slate-400">—</td>
                    </tr>
                    <tr className="border-t border-slate-100">
                      <td className="whitespace-nowrap px-3 py-2" title="初回訪問時間設定件数 ÷ 初回訪問件数">時間設定昇華率</td>
                      <td className="whitespace-nowrap px-3 py-2 text-right text-slate-400">—</td>
                      <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">{conversion == null ? <span className="text-slate-400">—</span> : `${conversion.toFixed(1)}%`}</td>
                      <td className="px-3 py-2 text-xs text-slate-500">初回訪問時間設定 {num(firstScheduled)}件 ÷ 初回訪問 {num(firstVisits)}件</td>
                      <td className="whitespace-nowrap px-3 py-2 text-right text-slate-400">—</td>
                    </tr>
                  </>
                )}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ---------- リスト状況：施設カルテの「リスト種類」ごとの施設数 ----------
function ListStatus() {
  const [scope, setScope] = useState<"mine" | "all">("mine");
  const { data, error, loading, reload } = useApi(() => unwrap(api.mypage["list-status"].$get({ query: { scope } })), [scope]);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <div role="tablist" aria-label="対象の施設" className="inline-flex rounded-lg bg-slate-100 p-0.5 text-sm">
          {(
            [
              ["mine", "自分の担当"],
              ["all", "全体"],
            ] as const
          ).map(([k, label]) => (
            <button
              key={k}
              role="tab"
              aria-selected={scope === k}
              onClick={() => setScope(k)}
              className={`rounded-md px-4 py-1.5 font-medium ${scope === k ? "bg-white text-indigo-700 shadow-sm" : "text-slate-600 hover:text-slate-900"}`}
            >
              {label}
            </button>
          ))}
        </div>
        <span className="text-xs text-slate-500">{scope === "mine" ? "営業担当に自分の名前が入っている施設だけ" : "登録されているすべての施設"}</span>
      </div>
      {error ? <ErrorBox message={error} onRetry={reload} /> : !data || (loading && !data) ? <Loading /> : <ListStatusTable data={data} />}
    </div>
  );
}

/** リスト種類ごとの施設数。バーは一番多い種類を100%にした長さ、比率は対象の施設全体に対する割合（協会カルテの業種別の施設数と同じ形） */
function ListStatusTable({ data }: { data: MyListStatus }) {
  const rows = [...data.list_types.map((t) => ({ key: String(t.id), name: t.is_active ? t.name : `${t.name}（無効）`, count: t.count, user_count: t.user_count })), { key: "none", name: data.none.name, count: data.none.count, user_count: data.none.user_count }];
  const max = Math.max(1, ...rows.map((r) => r.count));
  const total = data.total;
  return (
    <Card title="リスト種類別の施設数">
      {total === 0 ? (
        <p className="py-6 text-center text-sm text-slate-400">{data.scope === "mine" ? "営業担当が自分の施設がまだありません" : "施設がまだありません"}</p>
      ) : (
        <>
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-slate-100 text-left text-xs text-slate-500">
                <th className="py-1.5 pr-2 font-medium">リスト種類</th>
                <th className="w-1/3 py-1.5 pr-2 font-medium" aria-label="施設数のグラフ" />
                <th className="py-1.5 pr-2 text-right font-medium">施設数</th>
                <th className="py-1.5 pr-2 text-right font-medium">比率</th>
                <th className="py-1.5 text-right font-medium">うちユーザー</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.key} className="border-b border-slate-50">
                  <td className={`py-1.5 pr-2 ${r.key === "none" ? "text-slate-500" : "text-slate-800"}`}>{r.name}</td>
                  <td className="py-1.5 pr-2">
                    <div className="h-2 rounded-full bg-slate-100">
                      <div className={`h-2 rounded-full ${r.key === "none" ? "bg-slate-300" : "bg-indigo-400"}`} style={{ width: `${(r.count / max) * 100}%` }} />
                    </div>
                  </td>
                  <td className="py-1.5 pr-2 text-right tabular-nums">{num(r.count)}</td>
                  <td className="py-1.5 pr-2 text-right tabular-nums text-slate-600">{((r.count / total) * 100).toFixed(1)}%</td>
                  <td className="py-1.5 text-right tabular-nums">{num(r.user_count)}</td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr className="text-slate-700">
                <td className="py-1.5 pr-2 font-medium">施設の合計</td>
                <td />
                <td className="py-1.5 pr-2 text-right font-medium tabular-nums">{num(total)}</td>
                <td className="py-1.5 pr-2 text-right tabular-nums text-slate-600">100.0%</td>
                <td className="py-1.5 text-right font-medium tabular-nums">{num(data.user_total)}</td>
              </tr>
            </tfoot>
          </table>
          <p className="mt-2 text-xs text-slate-500">比率は、対象の施設の合計に対する割合です。1つの施設に複数のリスト種類を付けられるので、合計が100%を超えることがあります。「未設定」はリスト種類が1つも付いていない施設です。</p>
        </>
      )}
    </Card>
  );
}

// ---------- 2ページ：自己分析 ----------
function Analysis() {
  const [scope, setScope] = useState<"closed" | "user">("closed");
  const { data, error, loading, reload } = useApi(() => unwrap(api.mypage.analysis.$get({ query: { scope } })), [scope]);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <div role="tablist" aria-label="対象の案件" className="inline-flex rounded-lg bg-slate-100 p-0.5 text-sm">
          {(
            [
              ["closed", "自己クローズ"],
              ["user", "自己ユーザー"],
            ] as const
          ).map(([k, label]) => (
            <button
              key={k}
              role="tab"
              aria-selected={scope === k}
              onClick={() => setScope(k)}
              className={`rounded-md px-4 py-1.5 font-medium ${scope === k ? "bg-white text-indigo-700 shadow-sm" : "text-slate-600 hover:text-slate-900"}`}
            >
              {label}
            </button>
          ))}
        </div>
        <span className="text-xs text-slate-500">
          {scope === "closed" ? "営業担当に自分の名前が入っている案件だけ" : "営業担当・台数担当のどちらか（両方でも）に自分の名前が入っている案件すべて"}
        </span>
      </div>
      {error ? <ErrorBox message={error} onRetry={reload} /> : !data || (loading && !data) ? <Loading /> : <AnalysisBody data={data} />}
    </div>
  );
}

function Kpi({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="rounded-lg bg-slate-50 px-3 py-2.5 ring-1 ring-inset ring-slate-200">
      <div className="text-xs text-slate-500">{label}</div>
      <div className="mt-0.5 text-xl font-semibold tabular-nums text-slate-900">{value}</div>
      {sub && <div className="mt-0.5 text-xs text-slate-400">{sub}</div>}
    </div>
  );
}

function AnalysisBody({ data }: { data: MyAnalysis }) {
  const s = data.summary;
  if (s.orders === 0)
    return (
      <Card>
        <Empty>{data.scope === "closed" ? "営業担当が自分の契約情報がまだありません" : "営業担当・台数担当が自分の契約情報がまだありません"}</Empty>
      </Card>
    );
  const productSlices = topSlices(data.products.map((p) => ({ label: p.name, value: p.orders })));
  const industrySlices = topSlices(data.industries.map((i) => ({ label: i.name, value: i.orders })));
  const avgRows = [...data.products].sort((a, b) => (b.avg_gross_profit ?? -1) - (a.avg_gross_profit ?? -1) || a.name.localeCompare(b.name, "ja"));
  return (
    <div className="space-y-4">
      <Card title="全体">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
          <Kpi label="受注件数" value={`${num(s.orders)}件`} sub={`契約 ${num(s.deals)}件`} />
          <Kpi label="1件あたり粗利" value={s.avg_gross_profit == null ? "—" : fmtP(s.avg_gross_profit)} sub="粗利が未入力の契約は除く" />
          <Kpi label="1契約あたり台数" value={dec(s.units_per_deal, "台")} sub="同じ施設・同じ日の契約は1契約" />
          <Kpi label="単月平均粗利" value={s.monthly_gross_profit == null ? "—" : fmtP(s.monthly_gross_profit)} sub={`合計 ${fmtP(s.gross_profit)} ÷ ${s.months}か月`} />
          <Kpi label="単月平均台数" value={dec(s.monthly_units, "台")} sub={`合計 ${num(s.units)}台 ÷ ${s.months}か月`} />
          <Kpi label="落率" value={pctOf(s.fall_rate)} sub={`受注した法人 ${num(s.companies)}社 ÷ 商談した法人 ${num(s.deal_companies)}社`} />
        </div>
        <p className="mt-2 text-xs text-slate-500">単月平均は、最初の契約の月から今月までの月数で割っています（契約のない月も1か月として数えます）。</p>
      </Card>

      <Card title="商材別受注件数">
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          <Donut slices={productSlices} unit="件" centerLabel="受注件数" />
          <HBars rows={data.products.map((p) => ({ key: p.name, label: p.name, value: p.orders, note: `${((p.orders / s.orders) * 100).toFixed(1)}%` }))} valueLabel="受注件数" color="#7c3aed" labelWidth="8rem" />
        </div>
      </Card>

      <Card title="商材別落率">
        <HBars
          rows={data.product_rates.map((p) => ({ key: p.name, label: p.name, value: (p.fall_rate ?? 0) * 100, note: p.deal_companies === 0 ? "商談なし" : `${num(p.companies)}社/${num(p.deal_companies)}社` }))}
          valueLabel="落率（右は 受注した法人/商談した法人）"
          color="#e11d48"
          labelWidth="8rem"
          format={(n) => `${n.toLocaleString(undefined, { maximumFractionDigits: 1 })}%`}
        />
        <p className="mt-2 text-xs text-slate-500">
          落率は、受注した法人の数 ÷ 商談した法人の数（全期間）です。商談した法人は、自分の「営業」の訪問記録がある法人、受注した法人は、そのうち契約情報がある法人です。商材別は、訪問記録に登録した商材ごとに数えます（商材を選んでいない訪問は、全体に入ります）。
        </p>
      </Card>

      <Card title="商材別平均粗利">
        <HBars rows={avgRows.map((p) => ({ key: p.name, label: p.name, value: p.avg_gross_profit ?? 0, note: `${num(p.orders)}件` }))} valueLabel="平均粗利（1件あたり）" color="#059669" labelWidth="8rem" format={(n) => fmtP(n)} />
      </Card>

      <Card title="業種別受注件数">
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          <Donut slices={industrySlices} unit="件" centerLabel="受注件数" />
          <HBars rows={data.industries.map((i) => ({ key: i.name, label: i.name, value: i.orders, note: `${((i.orders / s.orders) * 100).toFixed(1)}%` }))} valueLabel="受注件数" color="#d97706" labelWidth="8rem" />
        </div>
      </Card>

      <Card title="単月の粗利・台数">
        <HBars
          rows={[...data.months].reverse().map((m) => ({ key: m.month, label: `${m.month.slice(0, 4)}年${Number(m.month.slice(5))}月`, value: m.gross_profit, note: `${num(m.units)}台・${num(m.orders)}件` }))}
          valueLabel="粗利"
          color="#4f46e5"
          labelWidth="7rem"
          format={(n) => fmtP(n)}
        />
      </Card>
    </div>
  );
}
