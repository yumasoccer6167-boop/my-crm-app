import React from 'react';
import { Eye, EyeOff } from 'lucide-react';

// 「非表示項目」ページ：左のメニューから外したページや機能をストックしておく場所。
// ここで「メニューに戻す」を押すと元の場所に戻る。消すわけではないので、データはそのまま残る。
export default function HiddenItems({ catalog, hidden, onChange, onOpen }) {
  const hiddenList = catalog.filter(c => hidden.includes(c.id));
  const shownList = catalog.filter(c => !hidden.includes(c.id));
  const hide = (id) => onChange([...hidden, id]);
  const restore = (id) => onChange(hidden.filter(h => h !== id));

  const Row = ({ item, isHidden }) => (
    <li className="flex items-center gap-3 px-4 py-3">
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <span className="text-sm font-semibold text-slate-800">{item.label}</span>
          <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium text-slate-500">{item.kind}</span>
        </div>
        {item.note && <p className="mt-0.5 text-xs text-slate-500">{item.note}</p>}
      </div>
      {isHidden ? (
        <>
          {item.kind === 'ページ' && (
            <button onClick={() => onOpen(item.id)} className="px-3 py-1.5 text-xs font-medium text-slate-600 ring-1 ring-inset ring-slate-300 rounded-md hover:bg-slate-50">開く</button>
          )}
          <button onClick={() => restore(item.id)} className="px-3 py-1.5 text-xs font-medium text-white bg-indigo-600 rounded-md hover:bg-indigo-700 flex items-center gap-1">
            <Eye className="w-3.5 h-3.5" />メニューに戻す
          </button>
        </>
      ) : (
        <button onClick={() => hide(item.id)} className="px-3 py-1.5 text-xs font-medium text-slate-600 ring-1 ring-inset ring-slate-300 rounded-md hover:bg-slate-50 flex items-center gap-1">
          <EyeOff className="w-3.5 h-3.5" />非表示にする
        </button>
      )}
    </li>
  );

  return (
    <div className="space-y-6 max-w-3xl">
      <p className="text-sm text-slate-600">
        使わなくなったページや機能を、左のメニューやテレマリストのタブから外して、ここにしまっておけます。しまっても、データは消えません。いつでも「メニューに戻す」で元に戻せます。この設定は、あなたの画面だけに反映されます。
      </p>

      <section>
        <h3 className="text-sm font-semibold text-slate-700 mb-2">非表示にしている項目（{hiddenList.length}件）</h3>
        <div className="bg-white rounded-lg ring-1 ring-slate-200">
          {hiddenList.length === 0 ? (
            <p className="px-4 py-6 text-center text-sm text-slate-400">非表示にしている項目はありません</p>
          ) : (
            <ul className="divide-y divide-slate-100">{hiddenList.map(i => <Row key={i.id} item={i} isHidden />)}</ul>
          )}
        </div>
      </section>

      <section>
        <h3 className="text-sm font-semibold text-slate-700 mb-2">いまメニューに出している項目（{shownList.length}件）</h3>
        <div className="bg-white rounded-lg ring-1 ring-slate-200">
          <ul className="divide-y divide-slate-100">{shownList.map(i => <Row key={i.id} item={i} isHidden={false} />)}</ul>
        </div>
      </section>
    </div>
  );
}
