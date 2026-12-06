import { Scissors } from "lucide-react";

export default function Header() {
  return (
    <header className="flex items-center gap-3 py-6">
      <div className="rounded-xl bg-gradient-to-br from-violet-500 to-indigo-600 p-2.5">
        <Scissors className="h-6 w-6 text-white" />
      </div>
      <div>
        <h1 className="text-2xl font-bold tracking-tight">ClipinMoy</h1>
        <p className="text-sm text-zinc-400">AI Video Clipper untuk Sutradara Konten</p>
      </div>
    </header>
  );
}
