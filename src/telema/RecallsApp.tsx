import { createMemoryRouter, RouterProvider } from "react-router";
import { OpenCompany } from "./components/OpenCompany";
import { HostProvider } from "./lib/host";
import { MastersProvider } from "./lib/masters";
import { Recalls } from "./pages/Recalls";

// CRM本体はURLを使わずタブで画面を切り替えているので、ここもURLを変えないメモリ上のルーターで画面を切り替える
const router = createMemoryRouter([
  { path: "/", element: <div className="text-slate-900"><Recalls /></div> },
  { path: "/companies/:id", element: <OpenCompany /> },
]);

/** CRM本体（src/App.jsx）の「再コール」タブの中身。施設名を押すとテレマリストの顧客カルテを開く */
export default function RecallsApp({ onOpenCompany = () => {} }: { onOpenCompany?: (companyId: number) => void }) {
  return (
    <HostProvider value={{ appointmentTemplates: [], successCases: [], openSuccessCase: () => {}, createSuccessCase: () => {}, openCompany: onOpenCompany }}>
      <MastersProvider>
        <RouterProvider router={router} />
      </MastersProvider>
    </HostProvider>
  );
}
