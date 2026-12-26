import { LoginForm } from "@/features/auth/LoginForm";

export const metadata = { title: "Sign in" };

export default function LoginPage() {
  return <main className="login-page"><LoginForm /></main>;
}
