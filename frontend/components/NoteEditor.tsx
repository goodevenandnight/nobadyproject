"use client";

import { SaveOutlined, ShareAltOutlined } from "@ant-design/icons";
import { Alert, Button, Card, Form, Input, Select, Space, Spin, Typography } from "antd";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { MarkdownPreview } from "@/components/MarkdownPreview";
import { api, describeError } from "@/lib/api";
import type { KbNote, KbPreview, TagCount } from "@/lib/types";

const { TextArea } = Input;

interface NoteEditorProps {
  note?: KbNote;
}

export function NoteEditor({ note }: NoteEditorProps) {
  const router = useRouter();
  const [title, setTitle] = useState(note?.title ?? "");
  const [bodyMd, setBodyMd] = useState(note?.body_md ?? "");
  const [folder, setFolder] = useState(note?.folder ?? "");
  const [tags, setTags] = useState<string[]>(note?.tags ?? []);
  const [tagOptions, setTagOptions] = useState<TagCount[]>([]);
  const [preview, setPreview] = useState<KbPreview | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .listTags("note")
      .then(setTagOptions)
      .catch(() => setTagOptions([]));
  }, []);

  useEffect(() => {
    let alive = true;
    setPreviewing(true);
    const timer = setTimeout(() => {
      api
        .previewKbNote(bodyMd)
        .then((result) => {
          if (alive) {
            setPreview(result);
          }
        })
        .catch((err: unknown) => {
          if (alive) {
            setError(describeError(err));
          }
        })
        .finally(() => {
          if (alive) {
            setPreviewing(false);
          }
        });
    }, 300);
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [bodyMd]);

  const save = useCallback(
    async (redirect = true): Promise<KbNote | null> => {
      if (!title.trim()) {
        setError("标题不能为空");
        return null;
      }
      setSaving(true);
      try {
        const payload = {
          title: title.trim(),
          body_md: bodyMd,
          folder: folder.trim() || null,
          tags,
        };
        const saved = note
          ? await api.updateKbNote(note.id, payload)
          : await api.createKbNote(payload);
        setError(null);
        if (redirect) {
          router.push(`/knowledge/${saved.id}`);
        }
        return saved;
      } catch (err) {
        setError(describeError(err));
        return null;
      } finally {
        setSaving(false);
      }
    },
    [bodyMd, folder, note, router, tags, title],
  );

  const saveAndPublish = async () => {
    const saved = await save(false);
    if (!saved) {
      return;
    }
    try {
      const result = await api.publishNoteToBlog(saved.id);
      router.push(`/blog/${result.post_id}`);
    } catch (err) {
      setError(describeError(err));
    }
  };

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
        <Typography.Title level={4} style={{ margin: 0 }}>
          {note ? "编辑笔记" : "新建笔记"}
        </Typography.Title>
        <Space>
          <Button icon={<ShareAltOutlined />} onClick={() => void saveAndPublish()} loading={saving}>
            保存并转博客草稿
          </Button>
          <Button type="primary" icon={<SaveOutlined />} onClick={() => void save()} loading={saving}>
            保存
          </Button>
        </Space>
      </Space>

      {error ? (
        <Alert type="error" showIcon message={error} closable onClose={() => setError(null)} />
      ) : null}

      <Form layout="vertical">
        <Space size={12} wrap style={{ width: "100%" }}>
          <Form.Item label="标题" required style={{ minWidth: 320, flex: 1 }}>
            <Input
              value={title}
              maxLength={200}
              onChange={(event) => setTitle(event.target.value)}
              placeholder="例如：squashfs 提取失败的三类原因"
            />
          </Form.Item>
          <Form.Item label="文件夹" style={{ width: 220 }}>
            <Input
              value={folder}
              maxLength={255}
              onChange={(event) => setFolder(event.target.value)}
              placeholder="如 固件/IPC"
            />
          </Form.Item>
          <Form.Item label="标签" style={{ minWidth: 280 }}>
            <Select
              mode="tags"
              value={tags}
              onChange={setTags}
              tokenSeparators={[",", "，"]}
              options={tagOptions.map((item) => ({ value: item.name, label: item.name }))}
              style={{ minWidth: 260 }}
            />
          </Form.Item>
        </Space>
      </Form>

      <div className="split-editor">
        <Card size="small" title="Markdown" className="editor-pane">
          <TextArea
            value={bodyMd}
            onChange={(event) => setBodyMd(event.target.value)}
            autoSize={{ minRows: 22, maxRows: 32 }}
            placeholder={"写作支持 [[双链]] 与 [资料](asset://uuid)。\n\n# 标题\n\n正文…"}
          />
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {bodyMd.length} 字符 · 预览由服务端渲染（300ms 防抖）
          </Typography.Text>
        </Card>
        <Card
          size="small"
          title={
            <Space>
              <span>预览</span>
              {previewing ? <Spin size="small" /> : null}
            </Space>
          }
          className="preview-pane"
        >
          <MarkdownPreview html={preview?.html ?? ""} emptyText="输入正文后显示预览" />
          {preview && preview.links.length > 0 ? (
            <Typography.Paragraph type="secondary" style={{ marginTop: 16, marginBottom: 0 }}>
              双链 {preview.links.filter((link) => link.resolved).length}/
              {preview.links.length} 已解析
            </Typography.Paragraph>
          ) : null}
        </Card>
      </div>
    </Space>
  );
}
