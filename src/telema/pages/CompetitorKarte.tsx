import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import type { CompetitorKarte as Karte } from "../types";
import { api, unwrap } from "../lib/api";
import { fmtDateTime } from "../lib/format";
import { useApi } from "../lib/useApi";
import { useMasters } from "../lib/masters";
import { CompetitorForm } from "../components/CompetitorForm";
import { Button, Card, Empty, ErrorBox, Loading } from "../components/ui";

const num = (n: number) => n.toLocaleString();
const unset = <span className="text-slate-300">未入力</span>;

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-lg bg-white px-4 py-3 ring-1 ring-slate-200">
      <div className="text-xs text-slate-500">{label}</div>
      <div className="mt-0.5 text-2xl font-semibold tabular-nums text-slate-900">{num(value)}</div>
    </div>
  );
}

/** 競合カルテ：代表者名・HP・商材・賛助会員に入っている協会と、その企業が入っている施設 */
export function CompetitorKarte() {
  const { id = "" } = useParams();
  const { data, error, loading, reload } = useApi(() => unwrap(api.competitors[":id"].$get({ param: { id } })), [id]);

  return (
    <div className="space-y-4">
      <Link to="/competitors" className="text-sm text-indigo-700 hover:underline">
        ← 競合企業の一覧に戻る
      </Link>
      {error ? (
        <ErrorBox message={error} onRetry={reload} />
      ) : loading && !data ? (
        <Loading />
      ) : (
        data && (
          <>
            <div>
              <h1 className="text-lg font-semibold text-slate-900">{data.competitor.name}</h1>
              <p className="mt-0.5 text-xs text-slate-500">競合カルテ</p>
            </div>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <Stat label="導入施設数" value={data.metrics.facility_count} />
              <Stat label="うち当社ユーザー" value={data.metrics.user_facility_count} />
              <Stat label="商材数" value={data.services.length} />
              <Stat label="賛助会員の協会数" value={data.associations.length} />
            </div>
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              <Profile karte={data} onSaved={reload} />
              <Usage karte={data} />
            </div>
            <Facilities karte={data} />
          </>
        )
      )}
    </div>
  );
}

function Profile({ karte, onSaved }: { karte: Karte; onSaved: () => void }) {
  const c = karte.competitor;
  const { me } = useMasters();
  const navigate = useNavigate();
  const [editing, setEditing] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  async function remove() {
    if (!confirm(`競合カルテ「${c.name}」を削除しますか？\n協会の賛助会員には、企業名だけが残ります。`)) return;
    setMessage(null);
    try {
      await unwrap(api.competitors[":id"].deactivate.$post({ param: { id: String(c.id) } }));
      navigate("/competitors");
    } catch (e) {
      setMessage(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <Card title="企業の情報" action={!editing && <Button size="sm" onClick={() => { setMessage(null); setEditing(true); }}>編集</Button>}>
      {editing ? (
        <CompetitorForm
          initial={{
            name: c.name,
            representative_name: c.representative_name ?? "",
            website_url: c.website_url ?? "",
            services: karte.services.map((s) => ({ key: s.id, id: s.id, name: s.name })),
            association_ids: karte.associations.map((a) => a.id),
          }}
          submitLabel="保存"
          onCancel={() => setEditing(false)}
          onSubmit={async (json) => {
            await unwrap(api.competitors[":id"].$patch({ param: { id: String(c.id) }, json }));
            setEditing(false);
            onSaved();
          }}
        />
      ) : (
        <dl className="space-y-3 text-sm">
          <div>
            <dt className="text-xs text-slate-500">代表者名</dt>
            <dd className="mt-0.5 text-slate-900">{c.representative_name ?? unset}</dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500">HP</dt>
            <dd className="mt-0.5">
              {c.website_url ? (
                <a href={c.website_url} target="_blank" rel="noopener noreferrer" className="break-all text-indigo-700 hover:underline">
                  {c.website_url}
                </a>
              ) : (
                unset
              )}
            </dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500">商材</dt>
            <dd className="mt-1">
              {karte.services.length === 0 ? (
                unset
              ) : (
                <ul className="flex flex-wrap gap-1.5">
                  {karte.services.map((s) => (
                    <li key={s.id} className="rounded-full bg-indigo-50 px-2.5 py-0.5 text-indigo-800 ring-1 ring-indigo-200">
                      {s.name}
                    </li>
                  ))}
                </ul>
              )}
            </dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500">賛助会員に入っている協会</dt>
            <dd className="mt-1">
              {karte.associations.length === 0 ? (
                unset
              ) : (
                <ul className="flex flex-wrap gap-1.5">
                  {karte.associations.map((a) => (
                    <li key={a.id} className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-emerald-800 ring-1 ring-emerald-200">
                      {a.name}
                    </li>
                  ))}
                </ul>
              )}
            </dd>
          </div>
          <div className="flex items-center justify-between gap-2">
            <p className="text-[11px] text-slate-400">最終更新 {fmtDateTime(c.updated_at)}</p>
            {(me.role === "admin" || me.role === "manager") && (
              <Button size="sm" variant="danger" onClick={() => void remove()}>
                削除
              </Button>
            )}
          </div>
          {message && <ErrorBox message={message} />}
        </dl>
      )}
    </Card>
  );
}

/** 商材ごとの導入施設数 */
function Usage({ karte }: { karte: Karte }) {
  const max = Math.max(1, ...karte.service_usage.map((u) => u.facility_count));
  return (
    <Card title="商材ごとの導入施設数">
      {karte.service_usage.length === 0 ? (
        <Empty>商材も導入施設もまだありません</Empty>
      ) : (
        <table className="w-full text-sm">
          <tbody>
            {karte.service_usage.map((u) => (
              <tr key={u.name ?? "__none"} className="border-b border-slate-50">
                <td className={`py-1.5 pr-3 ${u.name ? "text-slate-800" : "text-slate-400"}`}>{u.name ?? "サービス未入力"}</td>
                <td className="w-1/2 py-1.5 pr-3">
                  <div className="h-2 rounded-full bg-slate-100">
                    <div className="h-2 rounded-full bg-indigo-400" style={{ width: `${(u.facility_count / max) * 100}%` }} />
                  </div>
                </td>
                <td className="py-1.5 text-right tabular-nums">{num(u.facility_count)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  );
}

function Facilities({ karte }: { karte: Karte }) {
  return (
    <Card title="導入している施設">
      {karte.facilities.length === 0 ? (
        <Empty>顧客カルテの営業情報「現状の制作企業」で登録した施設が、ここに出ます</Empty>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[640px] text-sm">
            <thead>
              <tr className="border-b border-slate-100 text-left text-xs text-slate-500">
                <th className="py-1.5 pr-3 font-medium">施設名</th>
                <th className="py-1.5 pr-3 font-medium">法人名</th>
                <th className="py-1.5 pr-3 font-medium">地域</th>
                <th className="py-1.5 pr-3 font-medium">サービス</th>
                <th className="py-1.5 font-medium">メモ</th>
              </tr>
            </thead>
            <tbody>
              {karte.facilities.map((f) => (
                <tr key={f.vendor_id} className="border-b border-slate-50 align-top">
                  <td className="py-1.5 pr-3">
                    <Link to={`/companies/${f.company_id}`} className="text-indigo-700 hover:underline">
                      {f.company_name}
                    </Link>
                    {f.is_user === 1 && <span className="ml-1.5 rounded bg-emerald-50 px-1 text-[10px] text-emerald-800 ring-1 ring-emerald-200">ユーザー</span>}
                  </td>
                  <td className="py-1.5 pr-3 text-slate-700">{f.organization_name ?? "—"}</td>
                  <td className="py-1.5 pr-3 text-slate-700">{[f.prefecture, f.city].filter(Boolean).join(" ") || "—"}</td>
                  <td className="py-1.5 pr-3 text-slate-700">{f.service_name ?? <span className="text-slate-400">未入力</span>}</td>
                  <td className="whitespace-pre-wrap py-1.5 text-slate-600">{f.memo}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {karte.truncated && <p className="mt-2 text-xs text-slate-400">件数が多いため、一部を表示しています。</p>}
        </div>
      )}
    </Card>
  );
}
