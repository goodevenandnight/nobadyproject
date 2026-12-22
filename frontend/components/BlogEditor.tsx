"use client";

import { CloudUploadOutlined, DeleteOutlined, SaveOutlined, StopOutlined } from "@ant-design/icons";
import {
  Alert,
  Button,
  Card,
  Form,
  Input,
  Modal,
  Select,
  Space,
  Tag,
  Typography,
} from "antd";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { MarkdownPreview } from "@/components/MarkdownPreview";
import { api, describeError } from "@/lib/api";
import { BLOG_STATUS_COLORS, BLOG_STATUS_LABELS, isValidSlug, slugify } from "@/lib/blog";
import type { BlogPostDetail, BlogPreview, BlogWarning, TagCount } from "@/lib/types";

const { TextArea } = Input;

interface BlogEditorProps {
  post?: BlogPostDetail;
}

export function BlogEditor({ post }: BlogEditorProps) {
  const router = useRouter();
  const [current, setCurrent] = useState<BlogPostDetail | undefined>(post);
  const [title, setTitle] = useState(post?.title ?? "");
  const [slug, setSlug] = useState(post?.slug ?? "");
  const [summary, setSummary] = useState(post?.summary ?? "");
  const [bodyMd, setBodyMd] = useState(post?.body_md ?? "");
  const [tags, setTags] = useState<string[]>(post?.tags ?? []);
  const [tagOptions, setTagOptions] = useState<TagCount[]>([]);
  const [preview, setPreview] = useState<BlogPreview | null>(null);
  const [warnings, setWarnings] = useState<BlogWarning[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api
      .listTags("blog")
      .then(setTagOptions)
      .catch(() => setTagOptions([]));
  }, []);

  const refreshPreview = useCallback(async (postId: string) => {
    try {
      const result = await api.previewBlogPost(postId);
      setPreview(result);
      setWarnings(result.warnings);
    } catch (err) {
      setError(describeError(err));
    }
  }, []);

  useEffect(() => {
    if (current) {
      void refreshPreview(current.id);
    }
  }, [current, refreshPreview]);

  const save = async (): Promise<BlogPostDetail | null> => {
    if (!title.trim()) {
      setError("标题不能为空");
      return null;
    }
    if (slug.trim() && !isValidSlug(slug.trim())) {
      setError("slug 只能包含小写字母、数字与中划线（至少 2 个字符）");
      return null;
    }
    setBusy(true);
    try {
      const payload = {
        title: title.trim(),
        slug: slug.trim() || null,
        summary: summary.trim() || null,
        body_md: bodyMd,
        tags,
      };
      const saved = current
        ? await api.updateBlogPost(current.id, payload)
        : await api.createBlogPost(payload);
      setCurrent(saved);
      setSlug(saved.slug);
      setError(null);
      setNotice(`已保存草稿：${saved.slug}`);
      if (!post) {
        router.replace(`/blog/${saved.id}`);
      }
      return saved;
    } catch (err) {
      setError(describeError(err));
      return null;
    } finally {
      setBusy(false);
    }
  };

  const publish = async () => {
    const saved = current ?? (await save());
    if (!saved) {
      return;
    }
    setBusy(true);
    try {
      const result = await api.publishBlogPost(saved.id);
      setCurrent(result.post);
      setWarnings(result.warnings);
      setNotice(
        `已发布：${result.post.public_url ?? "（未配置公开域名）"} · ${result.rendered.posts} 篇文章 / ${result.rendered.pages} 个页面`,
      );
      await refreshPreview(saved.id);
      setError(null);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  };

  const unpublish = () => {
    if (!current) {
      return;
    }
    Modal.confirm({
      title: "下线文章",
      content: "下线后公开站将不再展示该文章（静态文件会被重建移除）。确认？",
      okButtonProps: { danger: true },
      onOk: async () => {
        setBusy(true);
        try {
          const result = await api.unpublishBlogPost(current.id);
          setCurrent({ ...current, status: "draft", public_url: null });
          setNotice(`已下线，公开站剩余 ${result.rendered.posts} 篇文章`);
          setError(null);
        } catch (err) {
          setError(describeError(err));
        } finally {
          setBusy(false);
        }
      },
    });
  };

  const remove = () => {
    if (!current) {
      return;
    }
    Modal.confirm({
      title: "删除文章",
      content: "仅草稿可删除。确认删除？",
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api.deleteBlogPost(current.id);
          router.replace("/blog");
        } catch (err) {
          setError(describeError(err));
        }
      },
    });
  };

  const published = current?.status === "published";

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
        <Space>
          <Typography.Title level={4} style={{ margin: 0 }}>
            {current ? "编辑文章" : "新建文章"}
          </Typography.Title>
          {current ? (
            <Tag color={BLOG_STATUS_COLORS[current.status]}>
              {BLOG_STATUS_LABELS[current.status] ?? current.status}
            </Tag>
          ) : null}
          {current?.public_url ? (
            <a href={current.public_url} target="_blank" rel="noreferrer">
              打开公开页面
            </a>
          ) : null}
        </Space>
        <Space>
          <Button icon={<SaveOutlined />} loading={busy} onClick={() => void save()}>
            保存草稿
          </Button>
          {published ? (
            <Button danger icon={<StopOutlined />} loading={busy} onClick={unpublish}>
              下线
            </Button>
          ) : (
            <Button type="primary" icon={<CloudUploadOutlined />} loading={busy} onClick={() => void publish()}>
              发布
            </Button>
          )}
          {current && !published ? (
            <Button danger type="text" icon={<DeleteOutlined />} onClick={remove}>
              删除
            </Button>
          ) : null}
        </Space>
      </Space>

      {error ? (
        <Alert type="error" showIcon message={error} closable onClose={() => setError(null)} />
      ) : null}
      {notice ? (
        <Alert type="success" showIcon message={notice} closable onClose={() => setNotice(null)} />
      ) : null}
      {warnings.length > 0 ? (
        <Alert
          type="warning"
          showIcon
          message="发布前提示"
          description={
            <ul style={{ margin: 0, paddingLeft: 18 }}>
              {warnings.map((warning) => (
                <li key={warning.code}>{warning.message}</li>
              ))}
            </ul>
          }
        />
      ) : null}

      <Form layout="vertical">
        <Space size={12} wrap style={{ width: "100%" }}>
          <Form.Item label="标题" required style={{ minWidth: 320, flex: 1 }}>
            <Input value={title} maxLength={200} onChange={(event) => setTitle(event.target.value)} />
          </Form.Item>
          <Form.Item label="slug（发布后不可修改）" style={{ width: 360 }}>
            <Space.Compact style={{ width: "100%" }}>
              <Input
                value={slug}
                maxLength={128}
                placeholder="留空则自动生成"
                onChange={(event) => setSlug(event.target.value)}
              />
              <Button onClick={() => setSlug(slugify(title))}>由标题生成</Button>
            </Space.Compact>
          </Form.Item>
          <Form.Item label="标签" style={{ minWidth: 260 }}>
            <Select
              mode="tags"
              value={tags}
              onChange={setTags}
              tokenSeparators={[",", "，"]}
              options={tagOptions.map((item) => ({ value: item.name, label: item.name }))}
              style={{ minWidth: 240 }}
            />
          </Form.Item>
        </Space>
        <Form.Item label="摘要（留空自动从正文提取）">
          <TextArea value={summary} maxLength={500} rows={2} onChange={(event) => setSummary(event.target.value)} />
        </Form.Item>
      </Form>

      <div className="split-editor">
        <Card size="small" title="Markdown" className="editor-pane">
          <TextArea
            value={bodyMd}
            onChange={(event) => setBodyMd(event.target.value)}
            autoSize={{ minRows: 22, maxRows: 32 }}
            placeholder={"# 标题\n\n正文…\n\n注意：公开站只允许绝对 http(s) 链接，[[双链]] 会转为纯文本。"}
          />
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {bodyMd.length} 字符
          </Typography.Text>
        </Card>
        <Card
          size="small"
          title={
            <Space>
              <span>预览（公开渲染规则）</span>
              {preview ? <Tag>{preview.word_count} 字</Tag> : null}
            </Space>
          }
          className="preview-pane"
        >
          <MarkdownPreview
            html={preview?.html ?? ""}
            emptyText={current ? "暂无内容" : "先保存草稿后可查看服务端预览"}
          />
          {current ? (
            <Button size="small" style={{ marginTop: 12 }} onClick={() => void refreshPreview(current.id)}>
              刷新预览（基于已保存内容）
            </Button>
          ) : null}
        </Card>
      </div>
    </Space>
  );
}
