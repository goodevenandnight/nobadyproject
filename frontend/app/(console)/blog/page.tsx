"use client";

import { PlusOutlined, ReloadOutlined, SyncOutlined } from "@ant-design/icons";
import {
  Alert,
  Button,
  Card,
  Col,
  Empty,
  Input,
  Row,
  Select,
  Space,
  Statistic,
  Table,
  Tag,
  Typography,
} from "antd";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { api, describeError } from "@/lib/api";
import { BLOG_STATUS_COLORS, BLOG_STATUS_LABELS } from "@/lib/blog";
import { formatDateTime } from "@/lib/format";
import type { BlogPost, BlogStatus, TagCount } from "@/lib/types";

const { Search } = Input;

export default function BlogPage() {
  const router = useRouter();
  const [posts, setPosts] = useState<BlogPost[]>([]);
  const [total, setTotal] = useState(0);
  const [status, setStatus] = useState<BlogStatus | null>(null);
  const [tags, setTags] = useState<TagCount[]>([]);
  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [tag, setTag] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const pageSize = 20;

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [list, blogStatus, tagList] = await Promise.all([
        api.listBlogPosts({
          status: statusFilter || undefined,
          q: query || undefined,
          tag: tag || undefined,
          limit: pageSize,
          offset: (page - 1) * pageSize,
        }),
        api.blogStatus(),
        api.listTags("blog"),
      ]);
      setPosts(list.items);
      setTotal(list.total);
      setStatus(blogStatus);
      setTags(tagList);
      setError(null);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setLoading(false);
    }
  }, [statusFilter, query, tag, page]);

  useEffect(() => {
    void load();
  }, [load]);

  const publish = (post: BlogPost) => {
    void (async () => {
      try {
        const result = await api.publishBlogPost(post.id);
        setNotice(`已发布：${result.post.public_url ?? post.slug}`);
        await load();
      } catch (err) {
        setError(describeError(err));
      }
    })();
  };

  const unpublish = (post: BlogPost) => {
    void (async () => {
      try {
        await api.unpublishBlogPost(post.id);
        setNotice("已下线");
        await load();
      } catch (err) {
        setError(describeError(err));
      }
    })();
  };

  const rebuild = async () => {
    try {
      const result = await api.rebuildBlog();
      setNotice(
        `静态站已重建：${result.rendered.posts} 篇文章 / ${result.rendered.tags} 个标签 / ${result.rendered.pages} 个页面（${result.duration_ms}ms）`,
      );
      await load();
    } catch (err) {
      setError(describeError(err));
    }
  };

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
        <Space direction="vertical" size={0}>
          <Typography.Title level={4} style={{ marginBottom: 0 }}>
            博客后台
          </Typography.Title>
          <Typography.Text type="secondary">
            草稿在后台编辑，发布后由服务端渲染为独立静态站（无 Cookie、无 API）。
          </Typography.Text>
        </Space>
        <Space>
          {status?.base_url ? (
            <a href={status.base_url} target="_blank" rel="noreferrer">
              <Button>预览公开站点</Button>
            </a>
          ) : (
            <Button disabled>未配置公开域名</Button>
          )}
          <Button icon={<SyncOutlined />} onClick={() => void rebuild()}>
            重建静态站
          </Button>
          <Button type="primary" icon={<PlusOutlined />} onClick={() => router.push("/blog/new")}>
            新建文章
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
      {status && !status.enabled ? (
        <Alert type="warning" showIcon message="博客功能已关闭：发布/下线/重建会返回 blog_disabled" />
      ) : null}

      <Row gutter={16}>
        <Col span={6}>
          <Card size="small">
            <Statistic title="已发布" value={status?.published_posts ?? 0} />
          </Card>
        </Col>
        <Col span={6}>
          <Card size="small">
            <Statistic title="草稿" value={status?.draft_posts ?? 0} />
          </Card>
        </Col>
        <Col span={6}>
          <Card size="small">
            <Statistic title="最近构建" value={formatDateTime(status?.last_built_at)} />
          </Card>
        </Col>
        <Col span={6}>
          <Card size="small">
            <Statistic title="公开域名" value={status?.base_url ?? "未配置"} />
          </Card>
        </Col>
      </Row>

      <Card>
        <Space wrap size={12} style={{ marginBottom: 12 }}>
          <Search
            placeholder="搜索标题或正文"
            allowClear
            enterButton
            style={{ width: 280 }}
            onSearch={(value) => {
              setQuery(value.trim());
              setPage(1);
            }}
          />
          <Select
            value={statusFilter}
            options={[
              { value: "", label: "全部状态" },
              { value: "draft", label: "草稿" },
              { value: "published", label: "已发布" },
            ]}
            style={{ width: 140 }}
            onChange={(value) => {
              setStatusFilter(value);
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
        </Space>
        <Table<BlogPost>
          size="small"
          rowKey="id"
          loading={loading}
          dataSource={posts}
          scroll={{ x: 1100 }}
          pagination={{
            current: page,
            pageSize,
            total,
            showSizeChanger: false,
            onChange: setPage,
          }}
          locale={{ emptyText: <Empty description="还没有文章，先新建一篇" /> }}
          columns={[
            {
              title: "标题",
              dataIndex: "title",
              render: (value: string, record) => (
                <Link href={`/blog/${record.id}`}>{value}</Link>
              ),
            },
            {
              title: "slug",
              dataIndex: "slug",
              width: 180,
              render: (value: string) => <Typography.Text code>{value}</Typography.Text>,
            },
            {
              title: "状态",
              dataIndex: "status",
              width: 100,
              render: (value: string) => (
                <Tag color={BLOG_STATUS_COLORS[value]}>{BLOG_STATUS_LABELS[value] ?? value}</Tag>
              ),
            },
            {
              title: "标签",
              dataIndex: "tags",
              width: 180,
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
              title: "发布时间",
              dataIndex: "published_at",
              width: 170,
              render: (value: string | null) => formatDateTime(value),
            },
            {
              title: "更新时间",
              dataIndex: "updated_at",
              width: 170,
              render: (value: string) => formatDateTime(value),
            },
            {
              title: "操作",
              width: 220,
              render: (_, record) => (
                <Space size={0}>
                  <Button type="link" size="small" onClick={() => router.push(`/blog/${record.id}`)}>
                    编辑
                  </Button>
                  {record.public_url ? (
                    <a href={record.public_url} target="_blank" rel="noreferrer">
                      <Button type="link" size="small">
                        查看
                      </Button>
                    </a>
                  ) : null}
                  {record.status === "published" ? (
                    <Button danger type="link" size="small" onClick={() => unpublish(record)}>
                      下线
                    </Button>
                  ) : (
                    <Button type="link" size="small" onClick={() => publish(record)}>
                      发布
                    </Button>
                  )}
                </Space>
              ),
            },
          ]}
        />
      </Card>
    </Space>
  );
}
