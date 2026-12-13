import { useState } from "react";
import { api, unwrap } from "../lib/api";
import { useApi } from "../lib/useApi";
import type { Facet } from "../types";
import { inputCls } from "./ui";

/** 一覧の絞り込みで「業種・施設類型が未設定の施設」を表す値 */
export const NO_INDUSTRY_VALUE = "__none__";
/** 一覧の絞り込みで、選んだ業種・施設類型をURLに並べるときの区切り */
const SEP = "|";
/** 最初に並べるフラグの数（これより多いときは「すべて表示」で開く） */
const SHOWN = 12;

const chipCls = (on: boolean) =>
  `rounded-2xl px-2.5 py-1 text-left text-xs font-medium ring-1 ring-inset ${on ? "bg-indigo-600 text-white ring-indigo-600" : "bg-white text-slate-700 ring-slate-300 hover:bg-slate-50"}`;

/** 多い順に並べたフラグ。選んでいるものは、折りたたんでいても必ず出す */
function useCollapsed(values: string[], selected: string[]) {
  const [all, setAll] = useState(false);
  const shown = all ? values : values.filter((v, i) => i < SHOWN || selected.includes(v));
  const more = values.length > SHOWN && (
    <button type="button" onClick={() => setAll(!all)} className="px-1.5 py-1 text-xs font-medium text-indigo-700 hover:underline">
      {all ? "たたむ" : `すべて表示（${values.length}件）`}
    </button>
  );
  return { shown, more };
}

/** 施設の「業種・施設類型」をフラグで1つ選ぶ。もう一度押すと外れる。選択肢は、いま施設に登録されている値。ない場合は、入力して追加できる */
export function IndustryPicker({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const facets = useApi(() => unwrap(api.companies.facets.$get({ query: {} })), []);
  const [added, setAdded] = useState<string[]>([]);
  const [text, setText] = useState("");
  const known = (facets.data?.industries ?? []).map((f) => f.value).filter((v) => v.trim() !== "");
  const values = [...known, ...[...added, value].filter((v, i, a) => v && !known.includes(v) && a.indexOf(v) === i)];
  const { shown, more } = useCollapsed(values, value ? [value] : []);

  function add() {
    const v = text.trim();
    if (!v) return;
    setAdded((cur) => [...cur, v]);
    onChange(v);
    setText("");
  }

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="業種・施設類型">
        {shown.map((v) => (
          <button key={v} type="button" aria-pressed={value === v} onClick={() => onChange(value === v ? "" : v)} className={chipCls(value === v)}>
            {v}
          </button>
        ))}
        {more}
        {facets.loading && !facets.data && <span className="text-xs text-slate-400">読み込み中…</span>}
      </div>
      <div className="flex gap-1.5">
        <input
          className={`${inputCls} min-w-0`}
          value={text}
          maxLength={100}
          placeholder="選択肢にないときは入力"
          aria-label="業種・施設類型を追加"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.nativeEvent.isComposing) {
              e.preventDefault();
              add();
            }
          }}
        />
        <button type="button" onClick={add} disabled={!text.trim()} className="shrink-0 rounded-md bg-white px-3 text-xs font-medium text-slate-700 ring-1 ring-inset ring-slate-300 hover:bg-slate-50 disabled:opacity-40">
          追加
        </button>
      </div>
    </div>
  );
}

/** テレマリストの一覧の絞り込み。業種・施設類型のフラグは、いくつでも選べる（どれかに当てはまる施設が出る） */
export function IndustryFilter({ value, options, onChange }: { value: string | undefined; options: Facet[]; onChange: (v: string | undefined) => void }) {
  const selected = value ? value.split(SEP) : [];
  const counts = new Map(options.filter((f) => f.value.trim() !== "").map((f) => [f.value, f.n]));
  // 絞り込み中の値が候補に無くても（ほかの条件で件数が変わったときなど）、外せるように出す
  const values = [...counts.keys(), ...selected.filter((v) => v !== NO_INDUSTRY_VALUE && !counts.has(v))];
  const { shown, more } = useCollapsed(values, selected);
  const toggle = (v: string) => {
    const next = selected.includes(v) ? selected.filter((x) => x !== v) : [...selected, v];
    onChange(next.length ? next.join(SEP) : undefined);
  };

  return (
    <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="業種・施設類型で絞り込み">
      <span className="mr-1 text-xs font-medium text-slate-500">業種・施設類型</span>
      {shown.map((v) => (
        <button key={v} type="button" aria-pressed={selected.includes(v)} onClick={() => toggle(v)} className={chipCls(selected.includes(v))}>
          {v}
          {counts.has(v) && <span className={`ml-1 ${selected.includes(v) ? "text-indigo-100" : "text-slate-400"}`}>{counts.get(v)}</span>}
        </button>
      ))}
      <button type="button" aria-pressed={selected.includes(NO_INDUSTRY_VALUE)} onClick={() => toggle(NO_INDUSTRY_VALUE)} className={chipCls(selected.includes(NO_INDUSTRY_VALUE))}>
        未設定
      </button>
      {more}
    </div>
  );
}
