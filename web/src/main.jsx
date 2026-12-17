import "@fontsource-variable/anek-latin/wdth.css";
import "./styles.css";

import { createRoot } from "react-dom/client";

import App from "./App.jsx";
import { session } from "./session.js";

session.start();
createRoot(document.getElementById("root")).render(<App />);
