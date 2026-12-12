import { lazy, Suspense } from "react";
import { Navigate, Outlet, createBrowserRouter, type RouteObject } from "react-router-dom";
import { HomePage } from "../pages/HomePage";
import { LoginPage } from "../pages/LoginPage";
import { NotFoundPage } from "../pages/NotFoundPage";
import { MorePage } from "../ui/WorkspaceNav";
import { ToolPage } from "../ui/Toolbar";
import { AppLayout } from "../ui/AppLayout";
import { RedirectIfSignedIn, RequireSession } from "./guards";
import { RootRedirect } from "./RootRedirect";

const TopicPage = lazy(() => import("../pages/TopicPage").then(module => ({ default: module.TopicPage })));
const InboxPage = lazy(() => import("../pages/InboxPage").then(module => ({ default: module.InboxPage })));
const ComparePage = lazy(() => import("../pages/ComparePage").then(module => ({ default: module.ComparePage })));
const PortfolioPage = lazy(() => import("../pages/PortfolioPage").then(module => ({ default: module.PortfolioPage })));
const SettingsPage = lazy(() => import("../pages/SettingsPage").then(module => ({ default: module.SettingsPage })));
const AdminKeysPage = lazy(() => import("../pages/AdminKeysPage").then(module => ({ default: module.AdminKeysPage })));

export const routes: RouteObject[] = [
  { path: "/", element: <RootRedirect /> },
  // Deployed OAuth return URI (and Android App Link); the callback handler checks the exact path.
  { path: "/oauth/complete", element: <RootRedirect /> },
  { path: "/login", element: <RedirectIfSignedIn><LoginPage /></RedirectIfSignedIn> },
  {
    element: <RequireSession><AppLayout>
      <Suspense fallback={<p className="meta" role="status">正在打开…</p>}><Outlet /></Suspense>
    </AppLayout></RequireSession>,
    children: [
      // The research home doubles as the new-research entry (design spec §4.2).
      { path: "/research", element: <HomePage /> },
      { path: "/more", element: <ToolPage><MorePage /></ToolPage> },
      { path: "/inbox", element: <ToolPage><InboxPage /></ToolPage> },
      { path: "/compare", element: <ToolPage><ComparePage /></ToolPage> },
      { path: "/portfolio", element: <ToolPage><PortfolioPage guardNavigation /></ToolPage> },
      { path: "/research/new", element: <Navigate to="/research" replace /> },
      { path: "/research/:topicId", element: <TopicPage /> },
      { path: "/settings", element: <SettingsPage /> },
      { path: "/admin/keys", element: <AdminKeysPage /> },
    ],
  },
  { path: "*", element: <NotFoundPage /> },
];

/** Opt in to React Router v7 behaviour now so the upgrade does not change semantics later. */
export const routerFuture = {
  v7_relativeSplatPath: true,
  v7_fetcherPersist: true,
  v7_normalizeFormMethod: true,
  v7_partialHydration: true,
  v7_skipActionErrorRevalidation: true,
} as const;

export const router: ReturnType<typeof createBrowserRouter> = createBrowserRouter(routes, { future: routerFuture });
