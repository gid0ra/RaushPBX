import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Route, Routes } from "react-router";

import { AuthProvider } from "./auth";
import { RequireAuth, RequireRole } from "./components/guards";
import { Layout } from "./components/Layout";
import { CallRecordsPage } from "./pages/calls/CallRecordsPage";
import { HomePage } from "./pages/HomePage";
import { MenusPage } from "./pages/ivr/MenusPage";
import { SchedulesPage } from "./pages/ivr/SchedulesPage";
import { SoundsPage } from "./pages/ivr/SoundsPage";
import { ExtensionsPage } from "./pages/extensions/ExtensionsPage";
import { LoginPage } from "./pages/LoginPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { QueuesPage } from "./pages/queues/QueuesPage";
import { RingGroupsPage } from "./pages/queues/RingGroupsPage";
import { PhonesPage } from "./pages/phones/PhonesPage";
import { VoicemailPage } from "./pages/voicemail/VoicemailPage";
import { RoutesPage } from "./pages/routes/RoutesPage";
import { SetupPage } from "./pages/SetupPage";
import { SystemPage } from "./pages/SystemPage";
import { TrunksPage } from "./pages/trunks/TrunksPage";

export function App({ queryClient = new QueryClient() }: { queryClient?: QueryClient }) {
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <BrowserRouter>
          <Routes>
            <Route element={<Layout />}>
              <Route path="login" element={<LoginPage />} />
              <Route path="setup" element={<SetupPage />} />
              <Route
                index
                element={
                  <RequireAuth>
                    <HomePage />
                  </RequireAuth>
                }
              />
              <Route
                path="extensions"
                element={
                  <RequireAuth>
                    <ExtensionsPage />
                  </RequireAuth>
                }
              />
              <Route
                path="trunks"
                element={
                  <RequireAuth>
                    <TrunksPage />
                  </RequireAuth>
                }
              />
              <Route
                path="routes"
                element={
                  <RequireAuth>
                    <RoutesPage />
                  </RequireAuth>
                }
              />
              <Route
                path="sounds"
                element={
                  <RequireAuth>
                    <SoundsPage />
                  </RequireAuth>
                }
              />
              <Route
                path="menus"
                element={
                  <RequireAuth>
                    <MenusPage />
                  </RequireAuth>
                }
              />
              <Route
                path="ring-groups"
                element={
                  <RequireAuth>
                    <RingGroupsPage />
                  </RequireAuth>
                }
              />
              <Route
                path="queues"
                element={
                  <RequireAuth>
                    <QueuesPage />
                  </RequireAuth>
                }
              />
              <Route
                path="phones"
                element={
                  <RequireAuth>
                    <PhonesPage />
                  </RequireAuth>
                }
              />
              <Route
                path="voicemail"
                element={
                  <RequireAuth>
                    <VoicemailPage />
                  </RequireAuth>
                }
              />
              <Route
                path="hours"
                element={
                  <RequireAuth>
                    <SchedulesPage />
                  </RequireAuth>
                }
              />
              <Route
                path="calls"
                element={
                  <RequireAuth>
                    <CallRecordsPage />
                  </RequireAuth>
                }
              />
              <Route
                path="system"
                element={
                  <RequireAuth>
                    <RequireRole role="admin">
                      <SystemPage />
                    </RequireRole>
                  </RequireAuth>
                }
              />
              <Route path="*" element={<NotFoundPage />} />
            </Route>
          </Routes>
        </BrowserRouter>
      </AuthProvider>
    </QueryClientProvider>
  );
}
