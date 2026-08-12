"use client";

import { useEffect } from "react";

export default function PwaRegistration() {
  useEffect(() => {
    if (!("serviceWorker" in navigator)) {
      return;
    }

    const isSecureContext =
      window.isSecureContext || window.location.hostname === "localhost";

    if (!isSecureContext) {
      return;
    }

    navigator.serviceWorker
      .register("/sw.js", {
        scope: "/",
        updateViaCache: "none",
      })
      .catch(() => {
        // The app remains fully usable in a normal browser tab when a browser
        // or managed device policy disables service workers.
      });
  }, []);

  return null;
}
