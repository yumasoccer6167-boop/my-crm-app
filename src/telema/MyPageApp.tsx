import { MyPage } from "./pages/MyPage";

/** CRM本体（src/App.jsx）の「マイページ」タブの中身（数字の自己認識・自己分析）。hiddenFeatures は、非表示項目に入れてある機能の id */
export default function MyPageApp({ hiddenFeatures = [] }: { hiddenFeatures?: string[] }) {
  return (
    <div className="text-slate-900">
      <MyPage hiddenFeatures={hiddenFeatures} />
    </div>
  );
}
