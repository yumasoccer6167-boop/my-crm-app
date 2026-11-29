import { createMemoryRouter, Navigate, RouterProvider } from "react-router";
import { OpenCompany } from "./components/OpenCompany";
import { HostProvider } from "./lib/host";
import { MastersProvider } from "./lib/masters";
import { CompetitorKarte } from "./pages/CompetitorKarte";
import { Competitors } from "./pages/Competitors";

// CRM本体はURLを使わずタブで画面を切り替えているので、ここもURLを変えないメモリ上のルーターで画面を切り替える
const router = createMemoryRouter([
  { path: "/", element: <Navigate to="/competitors" replace /> },
  { path: "/competitors", element: <div className="text-slate-900"><Competitors /></div> },
  { path: "/competitors/:id", element: <div className="text-slate-900"><CompetitorKarte /></div> },
  { path: "/companies/:id", element: <OpenCompany /> },
]);

/** CRM本体（src/App.jsx）の「競合企業分析」タブの中身：競合企業の一覧と競合カルテ。施設名を押すとテレマリストの顧客カルテを開く */
export default function CompetitorsApp({ onOpenCompany = () => {} }: { onOpenCompany?: (companyId: number) => void }) {
  return (
    <HostProvider value={{ appointmentTemplates: [], successCases: [], openSuccessCase: () => {}, createSuccessCase: () => {}, openCompany: onOpenCompany }}>
      <MastersProvider>
        <RouterProvider router={router} />
      </MastersProvider>
    </HostProvider>
  );
}
