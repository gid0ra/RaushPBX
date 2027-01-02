import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { createBrowserRouter, createRoutesFromElements, Route } from "react-router";
import { RouterProvider } from "react-router/dom";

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
import { RecordingsPage } from "./pages/recordings/RecordingsPage";
import { RingGroupsPage } from "./pages/queues/RingGroupsPage";
import { PhonesPage } from "./pages/phones/PhonesPage";
import { ExtensionReportPage } from "./pages/reports/ExtensionReportPage";
import { HoursReportPage } from "./pages/reports/HoursReportPage";
import { QueueReportPage } from "./pages/reports/QueueReportPage";
import { SummaryPage } from "./pages/reports/SummaryPage";
import { TrendsPage } from "./pages/reports/TrendsPage";
import { UsersPage } from "./pages/users/UsersPage";
import { VoicemailPage } from "./pages/voicemail/VoicemailPage";
import { RolesPage } from "./pages/roles/RolesPage";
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
  "/reports/trends": TrendsPage,
  "/calls": CallRecordsPage,
  "/recordings": RecordingsPage,
  "/system": SystemPage,
  "/system/update": SystemUpdatePage,
  "/system/network": SystemNetworkPage,
  "/system/backups": SystemBackupsPage,
  "/system/calls": SystemCallsPage,
  "/system/prompts": PromptsPage,
  "/system/users": UsersPage,
  "/system/roles": RolesPage,
};

const ROUTES = createRoutesFromElements(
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
  </Route>,
);

export function App({ queryClient = new QueryClient() }: { queryClient?: QueryClient }) {
  // A data router: only this kind can ask before a page with unsaved changes is left.
  const [router] = useState(() => createBrowserRouter(ROUTES));
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <RouterProvider router={router} />
      </AuthProvider>
    </QueryClientProvider>
  );
}
