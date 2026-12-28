import { useState } from "react";

import { api, errorMessage } from "../api";

// Envio de formulário: "salvando…", mensagem de erro e o fetch. Em caso de
// sucesso chama onSaved (o formulário costuma ser desmontado aí).
export function useSubmit(onSaved: () => void) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function send(path: string, method: string, body?: object) {
    setSaving(true);
    setError(null);
    try {
      await api(path, { method, body: body && JSON.stringify(body) });
      onSaved();
    } catch (err) {
      setError(errorMessage(err));
      setSaving(false);
    }
  }

  return { saving, error, setError, send };
}
