import LoginForm from "@/components/auth/LoginForm";

export default function LoginPage() {
  return (
    <main className="min-h-screen bg-[#060d1a] px-4 py-8 text-white">
      <div className="pointer-events-none fixed inset-0 overflow-hidden">
        <div className="absolute -right-28 -top-28 h-72 w-72 rounded-full bg-[#00d9b5]/10 blur-[100px]" />

        <div className="absolute -bottom-32 -left-28 h-80 w-80 rounded-full bg-[#4f8cff]/10 blur-[110px]" />
      </div>

      <div className="relative mx-auto flex min-h-[calc(100vh-4rem)] w-full max-w-[440px] items-center">
        <LoginForm />
      </div>
    </main>
  );
}