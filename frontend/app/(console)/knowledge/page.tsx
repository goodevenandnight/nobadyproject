"use client";

import { PlusOutlined, ReloadOutlined } from "@ant-design/icons";
import {
  Alert,
  Button,
  Card,
  Empty,
  Input,
  Modal,
  Select,
  Space,
  Table,
  Tag,
  Typography,
} from "antd";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { api, describeError } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import type { KbNoteListItem, TagCount } from "@/lib/types";

const { Search } = Input;

export default function KnowledgePage() {
  const router = useRouter();
  const [notes, setNotes] = useState<KbNoteListItem[]>([]);
  const [total, setTotal] = useState(0);
  const [tags, setTags] = useState<TagCount[]>([]);
  const [query, setQuery] = useState("");
  const [tag, setTag] = useState("");
  const [folder, setFolder] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const pageSize = 20;

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [list, tagList] = await Promise.all([
        api.listKbNotes({
          q: query || undefined,
          tag: tag || undefined,
          folder: folder || undefined,
          limit: pageSize,
          offset: (page - 1) * pageSize,
        }),
        api.listTags("note"),
      ]);
      setNotes(list.items);
      setTotal(list.total);
      setTags(tagList);
      setError(null);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setLoading(false);
    }
  }, [query, tag, folder, page]);

  useEffect(() => {
    void load();
  }, [load]);

  const remove = (note: KbNoteListItem) => {
    Modal.confirm({
      title: "删除笔记",
      content: `确认删除「${note.title}」？其他笔记中的双链会变成未解析（红链）。`,
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api.deleteKbNote(note.id);
          setNotice("笔记已删除");
          await load();
        } catch (err) {
          setError(describeError(err));
        }
      },
    });
  };

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
        <Space direction="vertical" size={0}>
          <Typography.Title level={4} style={{ marginBottom: 0 }}>
            知识库
          </Typography.Title>
          <Typography.Text type="secondary">
            Markdown 笔记 + [[双链]] + 标签/搜索，可一键转为博客草稿。
          </Typography.Text>
        </Space>
        <Space>
          <Button type="primary" icon={<PlusOutlined />} onClick={() => router.push("/knowledge/new")}>
            新建笔记
          </Button>
          <Button icon={<ReloadOutlined />} onClick={() => void load()} loading={loading}>
            刷新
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
        <Space wrap size={12}>
          <Search
            placeholder="搜索标题、正文或标签"
            allowClear
            enterButton
            style={{ width: 320 }}
            onSearch={(value) => {
              setQuery(value.trim());
              setPage(1);
            }}
          />
          <Select
            value={tag}
            options={[
              { value: "", label: "全部标签" },
              ...tags.map((item) => ({ value: item.name, label: `${item.name} (${item.count})` })),
            ]}
            style={{ width: 180 }}
            onChange={(value) => {
              setTag(value);
              setPage(1);
            }}
          />
          <Input
            value={folder}
            placeholder="按文件夹筛选（如 固件/IPC）"
            allowClear
            style={{ width: 240 }}
            onChange={(event) => setFolder(event.target.value)}
            onPressEnter={() => setPage(1)}
          />
          {query || tag || folder ? (
            <Button
              onClick={() => {
                setQuery("");
                setTag("");
                setFolder("");
                setPage(1);
              }}
            >
              清空筛选
            </Button>
          ) : null}
        </Space>
      </Card>

      <Card title={`笔记（共 ${total} 篇）`}>
        <Table<KbNoteListItem>
          size="small"
          rowKey="id"
          loading={loading}
          dataSource={notes}
          scroll={{ x: 1000 }}
          pagination={{
            current: page,
            pageSize,
            total,
            showSizeChanger: false,
            onChange: setPage,
          }}
          locale={{ emptyText: <Empty description="还没有笔记，先写一篇" /> }}
          columns={[
            {
              title: "标题",
              dataIndex: "title",
              render: (value: string, record) => (
                <Space direction="vertical" size={0}>
                  <Link href={`/knowledge/${record.id}`}>{value}</Link>
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    {record.excerpt || "（空笔记）"}
                  </Typography.Text>
                </Space>
              ),
            },
            {
              title: "标签",
              dataIndex: "tags",
              width: 200,
              render: (value: string[]) =>
                value.length === 0 ? (
                  <Typography.Text type="secondary">-</Typography.Text>
                ) : (
                  <Space size={[4, 4]} wrap>
                    {value.map((name) => (
                      <Tag key={name} color="blue">
                        {name}
                      </Tag>
                    ))}
                  </Space>
                ),
            },
            {
              title: "文件夹",
              dataIndex: "folder",
              width: 140,
              render: (value: string | null) => value || "-",
            },
            {
              title: "反链",
              dataIndex: "backlink_count",
              width: 70,
            },
            {
              title: "更新时间",
              dataIndex: "updated_at",
              width: 170,
              render: (value: string) => formatDateTime(value),
            },
            {
              title: "操作",
              width: 110,
              render: (_, record) => (
                <Space size={0}>
                  <Button type="link" size="small" onClick={() => router.push(`/knowledge/${record.id}/edit`)}>
                    编辑
                  </Button>
                  <Button danger type="link" size="small" onClick={() => remove(record)}>
                    删除
                  </Button>
                </Space>
              ),
            },
          ]}
        />
      </Card>
    </Space>
  );
}
