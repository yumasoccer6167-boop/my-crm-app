import { createMemoryRouter, RouterProvider } from "react-router";
import { OpenCompany } from "./components/OpenCompany";
import { HostProvider } from "./lib/host";
import { MastersProvider } from "./lib/masters";
import { SalesResults } from "./pages/SalesResults";

// CRM本体はURLを使わずタブで画面を切り替えているので、ここもURLを変えないメモリ上のルーターで画面を切り替える
const router = createMemoryRouter([
  { path: "/", element: <div className="text-slate-900"><SalesResults salesOnly /></div> },
  { path: "/companies/:id", element: <OpenCompany /> },
]);

/** CRM本体（src/App.jsx）の「営業結果管理」タブの中身。施設名を押すとテレマリストの顧客カルテを開く */
export default function SalesResultsApp({ onOpenCompany = () => {} }: { onOpenCompany?: (companyId: number) => void }) {
  return (
    <HostProvider value={{ appointmentTemplates: [], successCases: [], openSuccessCase: () => {}, createSuccessCase: () => {}, openCompany: onOpenCompany }}>
      <MastersProvider>
        <RouterProvider router={router} />
      </MastersProvider>
    </HostProvider>
  );
}
