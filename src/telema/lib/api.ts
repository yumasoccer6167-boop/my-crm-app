// /api/telema/* のクライアント。
// 元実装（Hono client）と同じ形で呼べる: api.companies[":id"].$get({ param: { id }, query: {...} })
// 認証は CRM 本体のログイントークン（localStorage の crm_token）をそのまま使う。

import type {
  AIUsageData,
  Association,
  AssociationKarte,
  AssociationMaster,
  CompetitorKarte,
  CompetitorList,
  Vendor,
  AssigneeMappingItem,
  CallExtraction,
  CallLog,
  CallStatus,
  ContractImportBatch,
  IndustryImportBatch,
  CustomerImportBatch,
  CustomerImportSummary,
  Company,
  CompanyDetailData,
  CompanyListData,
  Contact,
  Contract,
  CurrentUser,
  DuplicateCandidate,
  DashboardData,
  MonthlyCallsData,
  SalesResultsData,
  SalesScorecardData,
  AnalyticsData,
  AnalyticsPace,
  TargetsData,
  CalendarData,
  RecallsData,
  WorkdayResult,
  DailyReportData,
  DailyReportTemplate,
  OrgAssignment,
  OrgData,
  OrgDepartment,
  OrgHistoryItem,
  SalesBoardData,
  TeleapptData,
  Facet,
  AssociationGroup,
  AssociationPeers,
  GraphEdge,
  GraphNode,
  ListSource,
  ListType,
  PrefectureStat,
  UserAnalysis,
  RegionAnalysisData,
  MyAnalysis,
  MyListStatus,
  MyPagePlan,
  MyRule,
  MyRules,
  MyPageData,
  Section,
  AssociationOverview,
  AssociationMembers,
  VisitPurpose,
  RelationItem,
  ScheduleToday,
  NearbyUsers,
  Sibling,
  SummarySuggestion,
  UserRow,
  VisitTarget,
} from "../types";

type Args = { param?: Record<string, string>; query?: Record<string, string | number | undefined>; json?: unknown };
type Res<T> = { ok: boolean; status: number; json(): Promise<T>; blob(): Promise<Blob>; headers: { get(name: string): string | null } };
type Call<T> = (args?: Args) => Promise<Res<T>>;

/** API の形（パス → メソッド → レスポンス型）。サーバー側は telema/*.py */
type Api = {
  me: { $get: Call<CurrentUser> };
  statuses: { $get: Call<CallStatus[]>; $post: Call<CallStatus>; ":id": { $patch: Call<CallStatus> } };
  users: { $get: Call<UserRow[]> };
  associations: { $get: Call<AssociationMaster[]>; $post: Call<AssociationMaster>; ":id": { $patch: Call<AssociationMaster>; structure: { $patch: Call<AssociationMaster> }; karte: { $get: Call<AssociationKarte>; $patch: Call<AssociationKarte> }; supporters: { $put: Call<AssociationKarte> } } };
  competitors: { $get: Call<CompetitorList>; $post: Call<CompetitorKarte>; ":id": { $get: Call<CompetitorKarte>; $patch: Call<CompetitorKarte>; deactivate: { $post: Call<{ ok: true }> } } };
  vendors: { ":id": { $patch: Call<Vendor>; deactivate: { $post: Call<{ ok: true }> } } };
  "list-types": { $get: Call<ListType[]>; $post: Call<ListType>; ":id": { $patch: Call<ListType> } };
  sections: { $get: Call<Section[]>; $post: Call<Section>; ":id": { $patch: Call<Section> } };
  "visit-purposes": { $get: Call<VisitPurpose[]>; $post: Call<VisitPurpose>; ":id": { $patch: Call<VisitPurpose> } };
  "list-sources": { $get: Call<ListSource[]> };
  "visit-targets": { $get: Call<VisitTarget[]> };
  dashboard: { $get: Call<DashboardData>; "calls-monthly": { $get: Call<MonthlyCallsData> } };
  "sales-results": { $get: Call<SalesResultsData> };
  "sales-scorecard": { $get: Call<SalesScorecardData> };
  analytics: { $get: Call<AnalyticsData>; pace: { $get: Call<AnalyticsPace> } };
  targets: {
    $get: Call<TargetsData>;
    ":user_id": { ":month": { $put: Call<{ user_id: number; month: string; gross_profit: number; units: number; deals: number; first_visits: number; scheduled: number; scheduling: number }> } };
  };
  mypage: {
    $get: Call<MyPageData>;
    commit: { $put: Call<{ day: string; commit_gp: number | null; commit_units: number | null; commit_deals: number | null; comment: string | null }> };
    analysis: { $get: Call<MyAnalysis> };
    "list-status": { $get: Call<MyListStatus> };
    "next-week": { $put: Call<{ week_start: string; plan: MyPagePlan }> };
  };
  "my-rules": {
    $get: Call<MyRules>;
    $post: Call<MyRule>;
    ":id": { $patch: Call<MyRule>; deactivate: { $post: Call<{ ok: true }> } };
  };
  calendar: { $get: Call<CalendarData> };
  recalls: { $get: Call<RecallsData> };
  workdays: { ":user_id": { ":day": { $put: Call<WorkdayResult> } } };
  "daily-report": { $get: Call<DailyReportData>; template: { $get: Call<DailyReportTemplate>; $put: Call<DailyReportTemplate>; $delete: Call<DailyReportTemplate> } };
  "sales-board": { $get: Call<SalesBoardData> };
  teleappt: { $get: Call<TeleapptData> };
  org: {
    $get: Call<OrgData>;
    departments: { $post: Call<OrgDepartment>; ":id": { $patch: Call<OrgDepartment>; $delete: Call<{ id: number }> } };
    assignments: { $post: Call<OrgAssignment> };
    history: { $get: Call<{ user_id: number; items: OrgHistoryItem[] }> };
  };
  "prefecture-stats": { $get: Call<PrefectureStat[]> };
  "user-analysis": { $get: Call<UserAnalysis> };
  "region-analysis": { $get: Call<RegionAnalysisData> };
  "association-structure": { bulk: { $post: Call<{ updated: number }> } };
  "association-overview": { $get: Call<AssociationOverview>; ":id": { members: { $get: Call<AssociationMembers> } } };
  companies: {
    $get: Call<CompanyListData>;
    $post: Call<Company>;
    duplicates: { $get: Call<DuplicateCandidate[]> };
    /** 今の絞り込みを Excel（.xlsx）で受け取る。downloadFile で保存する */
    export: { $get: Call<unknown> };
    facets: { $get: Call<{ industries: Facet[]; prefectures: Facet[]; cities: Facet[]; products: Facet[] }> };
    "bulk-assign": { $post: Call<{ updated: number; unchanged: number; not_found: number }> };
    "bulk-status": { $post: Call<{ updated: number; unchanged: number; not_found: number }> };
    "bulk-associations": { $post: Call<{ updated: number; unchanged: number; not_found: number }> };
    "bulk-list-types": { $post: Call<{ updated: number; unchanged: number; not_found: number }> };
    "bulk-delete": { $post: Call<{ deleted: number; not_found: number }> };
    ":id": {
      $get: Call<CompanyDetailData>;
      $patch: Call<Company>;
      contacts: { $post: Call<Contact> };
      contracts: { $post: Call<Contract> };
      vendors: { $post: Call<Vendor> };
      associations: { $patch: Call<Association[]> };
      "list-types": { $patch: Call<ListType[]> };
      calls: { $get: Call<CallLog[]>; $post: Call<CallLog> };
      "association-peers": { $get: Call<AssociationPeers[]> };
      "nearby-users": { $get: Call<NearbyUsers> };
      siblings: { $post: Call<{ organization_id: number; siblings: Sibling[] }> };
      "leave-organization": { $post: Call<{ ok: true }> };
      headquarters: { $post: Call<{ is_headquarters: number; siblings: Sibling[] }> };
      "organization-name": { $post: Call<{ organization_id: number; name: string }> };
      relations: { $get: Call<RelationItem[]>; $post: Call<Record<string, unknown> & { id: number }> };
      summarize: { $post: Call<SummarySuggestion> };
    };
  };
  "ai-suggestions": { ":id": { decide: { $post: Call<{ ok: true; summary: string | null }> } } };
  contacts: { ":id": { $patch: Call<Contact> } };
  contracts: { ":id": { $patch: Call<Contract> } };
  products: { $get: Call<string[]> };
  calls: {
    ":id": {
      $patch: Call<CallLog>;
      deactivate: { $post: Call<{ ok: true }> };
      analyze: { $post: Call<{ ok: true; extraction: CallExtraction; next_call_at: string | null }> };
    };
  };
  schedule: { today: { $get: Call<ScheduleToday> }; done: { $post: Call<{ done: number; skipped: number }> } };
  ai: { status: { $get: Call<{ available: boolean }> } };
  admin: {
    "ai-usage": { $get: Call<AIUsageData> };
    "contract-import": { $post: Call<ContractImportBatch> };
    "industry-import": { $post: Call<IndustryImportBatch> };
    "customer-import": { $get: Call<CustomerImportSummary>; $post: Call<CustomerImportBatch> };
    "assignee-mapping": {
      $get: Call<{ column: string; items: AssigneeMappingItem[] }>;
      $post: Call<{ updated: number; counts: Record<string, number> }>;
    };
  };
  relations: {
    graph: { $get: Call<{ nodes: GraphNode[]; edges: GraphEdge[]; association_groups: AssociationGroup[] }> };
    ":id": { $patch: Call<Record<string, unknown>> };
  };
};

const BASE = "/api/telema";
const TOKEN_KEY = "crm_token";

function token(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

function request(method: string, segments: string[], args: Args = {}): Promise<Res<unknown>> {
  const path = segments.map((s) => (s.startsWith(":") ? encodeURIComponent(args.param?.[s.slice(1)] ?? "") : s)).join("/");
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(args.query ?? {})) if (v !== undefined && v !== "") qs.set(k, String(v));
  const headers: Record<string, string> = {};
  const t = token();
  if (t) headers.Authorization = `Bearer ${t}`;
  if (args.json !== undefined) headers["Content-Type"] = "application/json";
  const query = qs.toString();
  const sent = fetch(`${BASE}/${path}${query ? `?${query}` : ""}`, {
    method,
    headers,
    body: args.json === undefined ? undefined : JSON.stringify(args.json),
  });
  // 記録や予定を変えたら知らせる（CRM本体が、左メニューの再コールの件数を数え直す）
  if (method !== "GET") void sent.then((r) => r.ok && window.dispatchEvent(new Event("telema:changed"))).catch(() => {});
  return sent;
}

/** api.a.b[":id"] のようにたどったパスを覚えておき、$get / $post / $patch で送る */
function endpoint(segments: string[]): unknown {
  return new Proxy({}, {
    get(_, key) {
      if (typeof key !== "string") return undefined;
      if (key === "$get") return (a?: Args) => request("GET", segments, a);
      if (key === "$post") return (a?: Args) => request("POST", segments, a);
      if (key === "$patch") return (a?: Args) => request("PATCH", segments, a);
      if (key === "$put") return (a?: Args) => request("PUT", segments, a);
      if (key === "$delete") return (a?: Args) => request("DELETE", segments, a);
      return endpoint([...segments, key]);
    },
  });
}

export const api = endpoint([]) as Api;

export class ApiRequestError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code: string,
  ) {
    super(message);
  }
}

/** ファイル（Excel など）が返る API を呼んで、ブラウザのダウンロードとして保存する。エラー時はサーバーの日本語メッセージで throw する */
export async function downloadFile(p: Promise<Res<unknown>>, fallbackName: string): Promise<{ name: string; count: number | null }> {
  let res;
  try {
    res = await p;
  } catch {
    throw new ApiRequestError("サーバーに接続できません。ネットワークを確認してください", 0, "network_error");
  }
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as { error?: { code: string; message: string } } | null;
    throw new ApiRequestError(body?.error?.message ?? `エラーが発生しました (${res.status})`, res.status, body?.error?.code ?? "unknown");
  }
  // Content-Disposition の filename*=UTF-8''... をファイル名にする
  const m = /filename\*=UTF-8''([^;]+)/i.exec(res.headers.get("Content-Disposition") ?? "");
  let name = fallbackName;
  try {
    if (m) name = decodeURIComponent(m[1]!);
  } catch {
    // 読めなければ既定の名前
  }
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
  const count = Number(res.headers.get("X-Export-Count"));
  return { name, count: Number.isFinite(count) && res.headers.get("X-Export-Count") ? count : null };
}

/** レスポンスを検査し、エラー時はサーバーの日本語メッセージで throw する */
export async function unwrap<T>(p: Promise<Res<T>>): Promise<T> {
  let res;
  try {
    res = await p;
  } catch {
    throw new ApiRequestError("サーバーに接続できません。ネットワークを確認してください", 0, "network_error");
  }
  if (res.ok) return res.json();
  const body = (await res.json().catch(() => null)) as { error?: { code: string; message: string } } | null;
  throw new ApiRequestError(body?.error?.message ?? `エラーが発生しました (${res.status})`, res.status, body?.error?.code ?? "unknown");
}
