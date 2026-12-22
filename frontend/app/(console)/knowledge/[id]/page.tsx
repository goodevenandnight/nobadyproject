"use client";

import { ArrowLeftOutlined, DeleteOutlined, EditOutlined, ShareAltOutlined } from "@ant-design/icons";
import { Alert, Button, Card, Empty, List, Space, Tag, Typography } from "antd";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { MarkdownPreview } from "@/components/MarkdownPreview";
import { api, describeError } from "@/lib/api";
import { formatBytes, formatDateTime } from "@/lib/format";
import type { KbNote } from "@/lib/types";

export default function KnowledgeDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const noteId = params.id;
  const [note, setNote] = useState<KbNote | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setNote(await api.getKbNote(noteId));
      setError(null);
    } catch (err) {
      setError(describeError(err));
    }
  }, [noteId]);

  useEffect(() => {
    void load();
  }, [load]);

  const publishToBlog = async () => {
    setBusy(true);
    try {
      const result = await api.publishNoteToBlog(noteId);
      router.push(`/blog/${result.post_id}`);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  };

  const remove = () => {
    if (!note) {
      return;
    }
    void (async () => {
      setBusy(true);
      try {
        await api.deleteKbNote(note.id);
        router.replace("/knowledge");
      } catch (err) {
        setError(describeError(err));
      } finally {
        setBusy(false);
      }
    })();
  };

  const removeAsset = async (assetId: string) => {
    if (!note) {
      return;
    }
    try {
      await api.removeNoteAsset(note.id, assetId);
      setNotice("已移除资料引用");
      await load();
    } catch (err) {
      setError(describeError(err));
    }
  };

  if (!note) {
    return (
      <div style={{ padding: 24 }}>
        {error ? <Alert type="error" showIcon message={error} /> : <Card loading />}
      </div>
    );
  }

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
        <Space>
          <Link href="/knowledge">
            <Button icon={<ArrowLeftOutlined />}>知识库</Button>
          </Link>
          <Typography.Title level={4} style={{ margin: 0 }}>
            {note.title}
          </Typography.Title>
          {note.folder ? <Tag>{note.folder}</Tag> : null}
        </Space>
        <Space>
          <Button icon={<EditOutlined />} onClick={() => router.push(`/knowledge/${note.id}/edit`)}>
            编辑
          </Button>
          <Button type="primary" icon={<ShareAltOutlined />} loading={busy} onClick={() => void publishToBlog()}>
            转为博客草稿
          </Button>
          <Button danger icon={<DeleteOutlined />} onClick={remove} loading={busy}>
            删除
          </Button>
        </Space>
      </Space>

      {error ? (
        <Alert type="error" showIcon message={error} closable onClose={() => setError(null)} />
      ) : null}
      {notice ? (
        <Alert type="success" showIcon message={notice} closable onClose={() => setNotice(null)} />
      ) : null}

      <Card>
        <Space direction="vertical" size={12} style={{ width: "100%" }}>
          <Space size={[4, 4]} wrap>
            {note.tags.length === 0 ? (
              <Typography.Text type="secondary">暂无标签</Typography.Text>
            ) : (
              note.tags.map((name) => (
                <Tag key={name} color="blue">
                  {name}
                </Tag>
              ))
            )}
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              更新于 {formatDateTime(note.updated_at)}
            </Typography.Text>
          </Space>
          <MarkdownPreview html={note.html} emptyText="这篇笔记还没有正文" />
        </Space>
      </Card>

      <Card title={`出链（${note.links.length}）`} size="small">
        {note.links.length === 0 ? (
          <Typography.Text type="secondary">正文中没有 [[双链]]</Typography.Text>
        ) : (
          <Space size={[8, 8]} wrap>
            {note.links.map((link) =>
              link.resolved && link.note_id ? (
                <Link key={`${link.title}-${link.note_id}`} href={`/knowledge/${link.note_id}`}>
                  <Tag color="blue">{link.title}</Tag>
                </Link>
              ) : (
                <Tag key={link.title} color="red">
                  {link.title}（未解析）
                </Tag>
              ),
            )}
          </Space>
        )}
      </Card>

      <Card title={`反链（${note.backlinks.length}）`} size="small">
        {note.backlinks.length === 0 ? (
          <Typography.Text type="secondary">还没有其他笔记引用本篇</Typography.Text>
        ) : (
          <List
            size="small"
            dataSource={note.backlinks}
            renderItem={(item) => (
              <List.Item>
                <Link href={`/knowledge/${item.id}`}>{item.title}</Link>
              </List.Item>
            )}
          />
        )}
      </Card>

      <Card title={`引用资料（${note.asset_refs.length}）`} size="small">
        {note.asset_refs.length === 0 ? (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="正文里用 [文字](asset://uuid) 引用资料" />
        ) : (
          <List
            size="small"
            dataSource={note.asset_refs}
            renderItem={(item) => (
              <List.Item
                actions={[
                  <a key="preview" href={item.preview_url ?? item.download_url ?? "#"}>
                    预览
                  </a>,
                  <a key="download" href={item.download_url ?? "#"}>
                    下载
                  </a>,
                  <Button
                    key="remove"
                    type="link"
                    size="small"
                    danger
                    onClick={() => void removeAsset(item.asset_id)}
                  >
                    移除
                  </Button>,
                ]}
              >
                <List.Item.Meta
                  title={<Link href={`/library/${item.asset_id}`}>{item.title ?? "资料已删除"}</Link>}
                  description={
                    <Typography.Text type="secondary">
                      {item.mime ?? "-"} · {item.size === null ? "-" : formatBytes(item.size)}
                    </Typography.Text>
                  }
                />
              </List.Item>
            )}
          />
        )}
      </Card>
    </Space>
  );
}
