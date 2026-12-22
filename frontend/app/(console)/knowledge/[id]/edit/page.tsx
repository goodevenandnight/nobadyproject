"use client";

import { Alert, Card } from "antd";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";

import { NoteEditor } from "@/components/NoteEditor";
import { api, describeError } from "@/lib/api";
import type { KbNote } from "@/lib/types";

export default function EditKnowledgePage() {
  const params = useParams<{ id: string }>();
  const [note, setNote] = useState<KbNote | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    api
      .getKbNote(params.id)
      .then((result) => {
        if (alive) {
          setNote(result);
        }
      })
      .catch((err: unknown) => {
        if (alive) {
          setError(describeError(err));
        }
      });
    return () => {
      alive = false;
    };
  }, [params.id]);

  if (error) {
    return <Alert type="error" showIcon message={error} />;
  }
  if (!note) {
    return <Card loading />;
  }
  return <NoteEditor note={note} />;
}
