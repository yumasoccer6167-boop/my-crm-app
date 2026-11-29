import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { api, unwrap } from "../lib/api";
import { useApi } from "../lib/useApi";
import { CompetitorForm, EMPTY_COMPETITOR } from "../components/CompetitorForm";
import { filterByQuery } from "../components/SearchSelect";
import { Button, Card, Empty, ErrorBox, inputCls, Loading } from "../components/ui";

const num = (n: number) => n.toLocaleString();

/** 競合企業分析：競合企業の一覧（導入施設数の多い順）と、競合カルテの作成 */
export function Competitors() {
  const { data, error, loading, reload } = useApi(() => unwrap(api.competitors.$get()), []);
  const [creating, setCreating] = useState(false);
  const [query, setQuery] = useState("");
  const navigate = useNavigate();
  const items = filterByQuery(data?.items ?? [], query, (c) => [c.name, c.representative_name ?? "", ...c.services.map((s) => s.name), ...c.associations.map((a) => a.name)].join(" "));
  const max = Math.max(1, ...(data?.items ?? []).map((c) => c.facility_count));

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs text-slate-500">競合企業のカルテと、どの施設にどの競合企業のサービスが入っているかを見られます。</p>
        {!creating && (
          <Button variant="primary" onClick={() => setCreating(true)}>
            ＋競合カルテを作成
          </Button>
        )}
      </div>
      {creating && (
        <Card title="競合カルテを作成">
          <CompetitorForm
            initial={EMPTY_COMPETITOR}
            submitLabel="作成"
            onCancel={() => setCreating(false)}
            onSubmit={async (json) => {
              const karte = await unwrap(api.competitors.$post({ json }));
              navigate(`/competitors/${karte.competitor.id}`);
            }}
          />
        </Card>
      )}
      {error ? (
        <ErrorBox message={error} onRetry={reload} />
      ) : loading && !data ? (
        <Loading />
      ) : (
        data && (
          <>
            <div className="grid grid-cols-2 gap-3 sm:max-w-md">
              <div className="rounded-lg bg-white px-4 py-3 ring-1 ring-slate-200">
                <div className="text-xs text-slate-500">競合企業数</div>
                <div className="mt-0.5 text-2xl font-semibold tabular-nums text-slate-900">{num(data.items.length)}</div>
              </div>
              <div className="rounded-lg bg-white px-4 py-3 ring-1 ring-slate-200">
                <div className="text-xs text-slate-500">制作企業を登録した施設数</div>
                <div className="mt-0.5 text-2xl font-semibold tabular-nums text-slate-900">{num(data.facility_total)}</div>
              </div>
            </div>
            <Card title="競合企業の一覧（導入施設数の多い順）">
              {data.items.length === 0 ? (
                <Empty>競合企業はまだ登録されていません</Empty>
              ) : (
                <>
                  <input className={`${inputCls} mb-3 sm:max-w-sm`} value={query} onChange={(e) => setQuery(e.target.value)} placeholder="企業名・代表者名・商材・協会で絞り込み" aria-label="競合企業の絞り込み" />
                  <div className="overflow-x-auto">
                    <table className="w-full min-w-[720px] text-sm">
                      <thead>
                        <tr className="border-b border-slate-100 text-left text-xs text-slate-500">
                          <th className="py-1.5 pr-3 font-medium">企業名</th>
                          <th className="py-1.5 pr-3 font-medium">代表者名</th>
                          <th className="py-1.5 pr-3 font-medium">商材</th>
                          <th className="py-1.5 pr-3 font-medium">賛助会員の協会</th>
                          <th className="py-1.5 pr-3 font-medium">HP</th>
                          <th className="w-40 py-1.5 pr-3 font-medium">導入施設数</th>
                          <th className="py-1.5 text-right font-medium">うちユーザー</th>
                        </tr>
                      </thead>
                      <tbody>
                        {items.map((c) => (
                          <tr key={c.id} className="border-b border-slate-50 align-top">
                            <td className="py-2 pr-3">
                              <Link to={`/competitors/${c.id}`} className="font-medium text-indigo-700 hover:underline">
                                {c.name}
                              </Link>
                            </td>
                            <td className="py-2 pr-3 text-slate-700">{c.representative_name ?? <span className="text-slate-300">未入力</span>}</td>
                            <td className="py-2 pr-3 text-slate-700">{c.services.length ? c.services.map((s) => s.name).join("、") : <span className="text-slate-300">未入力</span>}</td>
                            <td className="py-2 pr-3 text-slate-700" title={c.associations.map((a) => a.name).join("\n")}>
                              {c.associations.length === 0 ? <span className="text-slate-300">なし</span> : `${c.associations.slice(0, 2).map((a) => a.name).join("、")}${c.associations.length > 2 ? ` ほか${c.associations.length - 2}件` : ""}`}
                            </td>
                            <td className="py-2 pr-3">
                              {c.website_url ? (
                                <a href={c.website_url} target="_blank" rel="noopener noreferrer" className="text-indigo-700 hover:underline">
                                  開く
                                </a>
                              ) : (
                                <span className="text-slate-300">—</span>
                              )}
                            </td>
                            <td className="py-2 pr-3">
                              <div className="flex items-center gap-2">
                                <div className="h-2 flex-1 rounded-full bg-slate-100">
                                  <div className="h-2 rounded-full bg-indigo-400" style={{ width: `${(c.facility_count / max) * 100}%` }} />
                                </div>
                                <span className="w-10 text-right tabular-nums">{num(c.facility_count)}</span>
                              </div>
                            </td>
                            <td className="py-2 text-right tabular-nums">{num(c.user_facility_count)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  {items.length === 0 && <Empty>条件に合う競合企業がありません</Empty>}
                </>
              )}
            </Card>
          </>
        )
      )}
    </div>
  );
}
