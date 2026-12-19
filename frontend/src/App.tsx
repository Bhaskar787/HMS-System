import { RouterProvider } from "react-router-dom";
import { AuthProvider } from "./features/auth/AuthProvider";
import { router } from "./app/router";
import { Toaster } from "sonner";
import "./App.css";

export default function App() {
  return <AuthProvider><RouterProvider router={router} /><Toaster position="top-right" richColors closeButton duration={4500} /></AuthProvider>;
}
