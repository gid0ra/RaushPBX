import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Route, Routes } from "react-router";

import { AuthProvider } from "./auth";
import { RequireAuth, RequireRole } from "./components/guards";
import { Layout } from "./components/Layout";
import { HomePage } from "./pages/HomePage";
import { ExtensionsPage } from "./pages/extensions/ExtensionsPage";
import { LoginPage } from "./pages/LoginPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { SystemPage } from "./pages/SystemPage";

export function App({ queryClient = new QueryClient() }: { queryClient?: QueryClient }) {
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <BrowserRouter>
          <Routes>
            <Route element={<Layout />}>
              <Route path="login" element={<LoginPage />} />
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
