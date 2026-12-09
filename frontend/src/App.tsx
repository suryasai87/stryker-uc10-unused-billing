import { lazy, Suspense } from "react";
import { Route, Routes } from "react-router-dom";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { Shell } from "@/components/Shell";
import { Skeleton } from "@/components/ui";
import { useMe } from "@/lib/me";
import { NoAccess } from "@/pages/NoAccess";

const HowItWorks = lazy(() => import("@/pages/HowItWorks"));
const Dashboard = lazy(() => import("@/pages/Dashboard"));
const Worklist = lazy(() => import("@/pages/Worklist"));
const LineDetail = lazy(() => import("@/pages/LineDetail"));
const PriorityReview = lazy(() => import("@/pages/PriorityReview"));
const Approvals = lazy(() => import("@/pages/Approvals"));
const Countries = lazy(() => import("@/pages/Countries"));
const AskGenie = lazy(() => import("@/pages/AskGenie"));
const Notifications = lazy(() => import("@/pages/Notifications"));
const DataModel = lazy(() => import("@/pages/DataModel"));
const Admin = lazy(() => import("@/pages/Admin"));

export default function App() {
  const { me, loading } = useMe();
  const gated = (el: React.ReactNode) => (me && me.roles.length === 0 ? <NoAccess /> : el);
  return (
    <Shell>
      <ErrorBoundary label="This page">
        <Suspense fallback={<Skeleton rows={6} />}>
          {loading && !me ? <Skeleton rows={6} /> : (
            <Routes>
              <Route path="/" element={<HowItWorks />} />
              <Route path="/dashboard" element={gated(<Dashboard />)} />
              <Route path="/lines" element={gated(<Worklist />)} />
              <Route path="/lines/:lineId" element={gated(<LineDetail />)} />
              <Route path="/priority" element={gated(<PriorityReview />)} />
              <Route path="/approvals" element={gated(<Approvals />)} />
              <Route path="/countries" element={gated(<Countries />)} />
              <Route path="/countries/:code" element={gated(<Countries />)} />
              <Route path="/genie" element={gated(<AskGenie />)} />
              <Route path="/notifications" element={gated(<Notifications />)} />
              <Route path="/data-model" element={gated(<DataModel />)} />
              <Route path="/admin" element={gated(<Admin />)} />
              <Route path="*" element={<HowItWorks />} />
            </Routes>
          )}
        </Suspense>
      </ErrorBoundary>
    </Shell>
  );
}
