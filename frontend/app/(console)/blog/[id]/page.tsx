"use client";

import { Alert, Card } from "antd";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";

import { BlogEditor } from "@/components/BlogEditor";
import { api, describeError } from "@/lib/api";
import type { BlogPostDetail } from "@/lib/types";

export default function EditBlogPostPage() {
  const params = useParams<{ id: string }>();
  const [post, setPost] = useState<BlogPostDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    api
      .getBlogPost(params.id)
      .then((result) => {
        if (alive) {
          setPost(result);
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
  if (!post) {
    return <Card loading />;
  }
  return <BlogEditor post={post} />;
}
