import "@/App.css";
import { lazy } from "react";
import { BrowserRouter, Routes, Route } from "react-router-dom";
import { AuthProvider } from "@/contexts/AuthContext";
import { BrandingProvider } from "@/contexts/BrandingContext";
import { ConfirmDialogProvider } from "@/contexts/ConfirmDialogContext";
import { Toaster } from "sonner";

import Login from "@/pages/Login";
import ProtectedRoute from "@/components/ProtectedRoute";
import AdminLayout from "@/components/AdminLayout";

const Dashboard = lazy(() => import("@/pages/Dashboard"));
const VehicleDetail = lazy(() => import("@/pages/VehicleDetail"));
const Vehicles = lazy(() => import("@/pages/Vehicles"));
const Bookings = lazy(() => import("@/pages/Bookings"));
const Customers = lazy(() => import("@/pages/Customers"));
const Drivers = lazy(() => import("@/pages/Drivers"));
const Payments = lazy(() => import("@/pages/Payments"));
const Maintenance = lazy(() => import("@/pages/Maintenance"));
const Branches = lazy(() => import("@/pages/Branches"));
const Promotions = lazy(() => import("@/pages/Promotions"));
const Reports = lazy(() => import("@/pages/Reports"));
const UsersRoles = lazy(() => import("@/pages/UsersRoles"));
const NotificationsPage = lazy(() => import("@/pages/Notifications"));
const Settings = lazy(() => import("@/pages/Settings"));
const AISmart = lazy(() => import("@/pages/AISmart"));
const Support = lazy(() => import("@/pages/Support"));
const Blogs = lazy(() => import("@/pages/Blogs"));
const Team = lazy(() => import("@/pages/Team"));
const Testimonials = lazy(() => import("@/pages/Testimonials"));
const CompanyProfile = lazy(() => import("@/pages/CompanyProfile"));
const ContactSubmissions = lazy(() => import("@/pages/ContactSubmissions"));
const AboutUs = lazy(() => import("@/pages/AboutUs"));
const TermsPage = lazy(() => import("@/pages/TermsPage"));
const DestinationsPage = lazy(() => import("@/pages/DestinationsPage"));
const MarketingPages = lazy(() => import("@/pages/MarketingPages"));
const FleetPage = lazy(() => import("@/pages/FleetPage"));
const BlogPage = lazy(() => import("@/pages/BlogPage"));

function App() {
  return (
    <div className="App">
      <Toaster position="top-right" richColors />
      <BrowserRouter>
        <BrandingProvider>
          <ConfirmDialogProvider>
          <AuthProvider>
            <Routes>
              <Route path="/login" element={<Login />} />
              <Route
                element={
                  <ProtectedRoute>
                    <AdminLayout />
                  </ProtectedRoute>
                }
              >
                <Route path="/" element={<Dashboard />} />
                <Route path="/vehicles" element={<Vehicles />} />
                <Route path="/vehicles/:id" element={<VehicleDetail />} />
                <Route path="/bookings" element={<Bookings />} />
                <Route path="/customers" element={<Customers />} />
                <Route path="/drivers" element={<Drivers />} />
                <Route path="/payments" element={<Payments />} />
                <Route path="/maintenance" element={<Maintenance />} />
                <Route path="/blogs" element={<Blogs />} />
                <Route path="/team" element={<Team />} />
                <Route path="/testimonials" element={<Testimonials />} />
                <Route path="/company" element={<CompanyProfile />} />
                <Route path="/contacts" element={<ContactSubmissions />} />
                <Route path="/about" element={<AboutUs />} />
                <Route path="/marketing" element={<MarketingPages />} />
                <Route path="/terms" element={<TermsPage />} />
                <Route path="/destinations" element={<DestinationsPage />} />
                <Route path="/fleet-page" element={<FleetPage />} />
                <Route path="/blog-page" element={<BlogPage />} />
                <Route path="/branches" element={<Branches />} />
                <Route path="/promotions" element={<Promotions />} />
                <Route path="/reports" element={<Reports />} />
                <Route path="/users" element={<UsersRoles />} />
                <Route path="/notifications" element={<NotificationsPage />} />
                <Route path="/support" element={<Support />} />
                <Route path="/settings" element={<Settings />} />
                <Route path="/ai" element={<AISmart />} />
              </Route>
            </Routes>
          </AuthProvider>
          </ConfirmDialogProvider>
        </BrandingProvider>
      </BrowserRouter>
    </div>
  );
}

export default App;
