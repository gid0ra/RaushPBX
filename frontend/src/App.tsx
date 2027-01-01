import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { BrowserRouter, Route, Routes } from "react-router";

import { AuthProvider } from "./auth";
import { RequireAuth } from "./components/guards";
import { Layout } from "./components/Layout";
import { CallRecordsPage } from "./pages/calls/CallRecordsPage";
import { HomePage } from "./pages/HomePage";
import { MenusPage } from "./pages/ivr/MenusPage";
import { SchedulesPage } from "./pages/ivr/SchedulesPage";
import { MusicPage } from "./pages/ivr/MusicPage";
import { SoundsPage } from "./pages/ivr/SoundsPage";
import { ExtensionsPage } from "./pages/extensions/ExtensionsPage";
import { LoginPage } from "./pages/LoginPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { PromptsPage } from "./pages/PromptsPage";
import { QueuesPage } from "./pages/queues/QueuesPage";
import { RingGroupsPage } from "./pages/queues/RingGroupsPage";
import { PhonesPage } from "./pages/phones/PhonesPage";
import { ExtensionReportPage } from "./pages/reports/ExtensionReportPage";
import { HoursReportPage } from "./pages/reports/HoursReportPage";
import { QueueReportPage } from "./pages/reports/QueueReportPage";
import { SummaryPage } from "./pages/reports/SummaryPage";
import { VoicemailPage } from "./pages/voicemail/VoicemailPage";
import { RoutesPage } from "./pages/routes/RoutesPage";
import { SetupPage } from "./pages/SetupPage";
import {
  SystemBackupsPage,
  SystemCallsPage,
  SystemNetworkPage,
  SystemPage,
  SystemUpdatePage,
} from "./pages/SystemPage";
import { TrunksPage } from "./pages/trunks/TrunksPage";
import type { PagePath } from "./permissions";

/** Every page behind the sign-in, by its path. */
const PAGES: Record<PagePath, () => ReactNode> = {
  "/": HomePage,
  "/extensions": ExtensionsPage,
  "/trunks": TrunksPage,
  "/routes": RoutesPage,
  "/sounds": SoundsPage,
  "/music": MusicPage,
  "/menus": MenusPage,
  "/ring-groups": RingGroupsPage,
  "/queues": QueuesPage,
  "/phones": PhonesPage,
  "/voicemail": VoicemailPage,
  "/hours": SchedulesPage,
  "/reports": SummaryPage,
  "/reports/queues": QueueReportPage,
  "/reports/extensions": ExtensionReportPage,
  "/reports/hours": HoursReportPage,
  "/calls": CallRecordsPage,
  "/system": SystemPage,
  "/system/update": SystemUpdatePage,
  "/system/network": SystemNetworkPage,
  "/system/backups": SystemBackupsPage,
  "/system/calls": SystemCallsPage,
  "/system/prompts": PromptsPage,
};

export function App({ queryClient = new QueryClient() }: { queryClient?: QueryClient }) {
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <BrowserRouter>
          <Routes>
            <Route element={<Layout />}>
              <Route path="login" element={<LoginPage />} />
              <Route path="setup" element={<SetupPage />} />
              {(Object.keys(PAGES) as PagePath[]).map((path) => {
                const Page = PAGES[path];
                return (
                  <Route
                    key={path}
                    path={path}
                    element={
                      <RequireAuth page={path}>
                        <Page />
                      </RequireAuth>
                    }
                  />
                );
              })}
              <Route path="*" element={<NotFoundPage />} />
            </Route>
          </Routes>
        </BrowserRouter>
      </AuthProvider>
    </QueryClientProvider>
  );
}
