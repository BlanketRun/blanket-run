import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// In WSL with the code on the Windows drive, file changes are only seen by polling.
export default defineConfig({
  plugins: [react()],
  server: { watch: { usePolling: Boolean(process.env.VITE_POLL) } },
});