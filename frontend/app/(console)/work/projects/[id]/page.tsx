"use client";

import { ArrowLeftOutlined, PlusOutlined, ReloadOutlined } from "@ant-design/icons";
import {
  Alert,
  Button,
  Card,
  Col,
  Descriptions,
  Empty,
  Form,
  Input,
  Modal,
  Progress,
  Radio,
  Row,
  Select,
  Space,
  Statistic,
  Table,
  Tabs,
  Tag,
  Typography,
} from "antd";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { ProjectTypeTag, WorkStatusTag } from "@/components/WorkStatusTag";
import { api, describeError } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import type {
  Job,
  JobArtifact,
  WorkItem,
  WorkLink,
  WorkLinkTargetType,
  WorkLog,
  WorkProject,
} from "@/lib/types";
import {
  ITEM_STATUS_OPTIONS,
  PRIORITY_LABELS,
  cycleLabel,
  dueLabel,
  progressColor,
} from "@/lib/work";

const { TextArea } = Input;
const TARGET_LABELS: Record<WorkLinkTargetType, string> = {
  asset: "资料库条目",
  note: "知识库笔记",
  job: "执行任务",
  artifact: "任务产物",
};

export default function WorkProjectDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const projectId = params.id;

  const [project, setProject] = useState<WorkProject | null>(null);
  const [items, setItems] = useState<WorkItem[]>([]);
  const [links, setLinks] = useState<WorkLink[]>([]);
  const [logs, setLogs] = useState<WorkLog[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const [itemOpen, setItemOpen] = useState(false);
  const [logOpen, setLogOpen] = useState(false);
  const [editOpen, setEditOpen] = useState(false);
  const [linkOpen, setLinkOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  const [targetType, setTargetType] = useState<WorkLinkTargetType>("asset");
  const [targetId, setTargetId] = useState<string>("");
  const [targetOptions, setTargetOptions] = useState<Array<{ value: string; label: string }>>([]);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [jobId, setJobId] = useState<string>("");
  const [artifacts, setArtifacts] = useState<JobArtifact[]>([]);

  const [itemForm] = Form.useForm();
  const [logForm] = Form.useForm();
  const [editForm] = Form.useForm();
  const [linkForm] = Form.useForm();

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [detail, itemList, linkList, logList] = await Promise.all([
        api.getWorkProject(projectId),
        api.listProjectItems(projectId, { limit: 100 }),
        api.listProjectLinks(projectId, { limit: 100, include_item_links: true }),
        api.listWorkLogs({ project_id: projectId, limit: 20 }),
      ]);
      setProject(detail);
      setItems(itemList.items);
      setLinks(linkList.items);
      setLogs(logList.items);
      setError(null);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  const searchTargets = useCallback(
    async (value: string) => {
      try {
        if (targetType === "asset") {
          const result = await api.listAssets({ q: value || undefined, limit: 20 });
          setTargetOptions(result.items.map((asset) => ({ value: asset.id, label: asset.title })));
        } else if (targetType === "note") {
          const result = await api.listKbNotes({ q: value || undefined, limit: 20 });
          setTargetOptions(result.items.map((note) => ({ value: note.id, label: note.title })));
        } else if (targetType === "job") {
          const result = await api.listJobs(undefined, 20, 0);
          setJobs(result.items);
          setTargetOptions(
            result.items.map((job) => ({
              value: job.id,
              label: `${job.tool_name} · ${job.status} · ${job.id.slice(0, 8)}`,
            })),
          );
        }
      } catch (err) {
        setError(describeError(err));
      }
    },
    [targetType],
  );

  const loadArtifacts = async (selectedJob: string) => {
    setJobId(selectedJob);
    setTargetId("");
    try {
      setArtifacts(await api.jobArtifacts(selectedJob));
    } catch (err) {
      setError(describeError(err));
    }
  };

  const submitItem = async () => {
    try {
      const values = await itemForm.validateFields();
      setSubmitting(true);
      await api.createWorkItem(projectId, {
        title: values.title,
        description_md: values.description_md,
        priority: values.priority,
        due_on: values.due_on,
      });
      setItemOpen(false);
      itemForm.resetFields();
      setNotice("任务已创建");
      await load();
    } catch (err) {
      if (err instanceof Error && err.name === "ValidationError") {
        return;
      }
      setError(describeError(err));
    } finally {
      setSubmitting(false);
    }
  };

  const submitLog = async () => {
    try {
      const values = await logForm.validateFields();
      setSubmitting(true);
      await api.createWorkLog({ ...values, project_id: projectId });
      setLogOpen(false);
      logForm.resetFields();
      setNotice("工作日志已记录");
      await load();
    } catch (err) {
      if (err instanceof Error && err.name === "ValidationError") {
        return;
      }
      setError(describeError(err));
    } finally {
      setSubmitting(false);
    }
  };

  const submitEdit = async () => {
    try {
      const values = await editForm.validateFields();
      setSubmitting(true);
      await api.updateWorkProject(projectId, values);
      setEditOpen(false);
      setNotice("项目已更新");
      await load();
    } catch (err) {
      if (err instanceof Error && err.name === "ValidationError") {
        return;
      }
      setError(describeError(err));
    } finally {
      setSubmitting(false);
    }
  };

  const submitLink = async () => {
    if (!targetId) {
      setError("请选择引用目标");
      return;
    }
    try {
      const values = await linkForm.validateFields();
      setSubmitting(true);
      await api.createProjectLink(projectId, {
        target_type: targetType,
        target_id: targetId,
        note: values.note,
      });
      setLinkOpen(false);
      linkForm.resetFields();
      setTargetId("");
      setNotice("引用已添加");
      await load();
    } catch (err) {
      if (err instanceof Error && err.name === "ValidationError") {
        return;
      }
      setError(describeError(err));
    } finally {
      setSubmitting(false);
    }
  };

  const changeStatus = async (status: string) => {
    try {
      await api.updateWorkProject(projectId, { status });
      setNotice("项目状态已更新");
      await load();
    } catch (err) {
      setError(describeError(err));
    }
  };

  const changeItemStatus = async (item: WorkItem, status: string) => {
    try {
      await api.updateWorkItem(item.id, { status });
      await load();
    } catch (err) {
      setError(describeError(err));
    }
  };

  const removeLink = async (link: WorkLink) => {
    try {
      await api.deleteWorkLink(link.id);
      setNotice("引用已删除");
      await load();
    } catch (err) {
      setError(describeError(err));
    }
  };

  const removeProject = () => {
    Modal.confirm({
      title: "删除项目",
      content: "将级联删除任务、项目级引用与工作日志，不可恢复。确认删除？",
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api.deleteWorkProject(projectId, true);
          router.replace("/work");
        } catch (err) {
          setError(describeError(err));
        }
      },
    });
  };

  const itemName = (itemId: string | null) =>
    items.find((item) => item.id === itemId)?.title ?? null;

  const linkRows = (rows: WorkLink[], group: "project" | "item") =>
    rows
      .filter((row) => (group === "project" ? row.project_id !== null : row.item_id !== null))
      .map((row) => ({ ...row, group }));

  const renderLinkTable = (rows: WorkLink[]) => (
    <Table<WorkLink & { group: string }>
      size="small"
      rowKey="id"
      dataSource={rows.map((row) => ({ ...row, group: row.item_id ? "item" : "project" }))}
      pagination={false}
      scroll={{ x: 900 }}
      locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无引用" /> }}
      columns={[
        {
          title: "目标",
          dataIndex: "target_title",
          render: (value: string | null, record) =>
            record.resolved ? (
              <Typography.Text>{value}</Typography.Text>
            ) : (
              <Typography.Text type="secondary">目标已删除：{value ?? "-"}</Typography.Text>
            ),
        },
        {
          title: "类型",
          dataIndex: "target_type",
          width: 100,
          render: (value: WorkLinkTargetType) => <Tag>{TARGET_LABELS[value]}</Tag>,
        },
        {
          title: "归属",
          width: 140,
          render: (_, record) =>
            record.item_id ? (
              <Typography.Text type="secondary">{itemName(record.item_id) ?? "任务"}</Typography.Text>
            ) : (
              <Tag color="blue">项目级</Tag>
            ),
        },
        {
          title: "用途备注",
          dataIndex: "note",
          width: 200,
          render: (value: string | null) => value || "-",
        },
        {
          title: "添加时间",
          dataIndex: "created_at",
          width: 170,
          render: (value: string) => formatDateTime(value),
        },
        {
          title: "操作",
          width: 70,
          render: (_, record) => (
            <Button danger type="link" size="small" onClick={() => void removeLink(record)}>
              删除
            </Button>
          ),
        },
      ]}
    />
  );

  if (!project) {
    return (
      <div style={{ padding: 24 }}>
        {error ? <Alert type="error" showIcon message={error} /> : <Card loading />}
      </div>
    );
  }

  const noteLinks = links.filter((link) => link.target_type === "note");

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
        <Space>
          <Link href="/work">
            <Button icon={<ArrowLeftOutlined />}>工作中心</Button>
          </Link>
          <Typography.Title level={4} style={{ margin: 0 }}>
            {project.name}
          </Typography.Title>
          <WorkStatusTag status={project.status} kind="project" />
          <ProjectTypeTag type={project.type} />
        </Space>
        <Space>
          <Select
            size="small"
            value={project.status}
            style={{ width: 110 }}
            options={[
              { value: "active", label: "进行中" },
              { value: "completed", label: "已完成" },
              { value: "archived", label: "已归档" },
            ]}
            onChange={(value) => void changeStatus(value)}
          />
          <Button
            onClick={() => {
              editForm.setFieldsValue({
                name: project.name,
                goal: project.goal,
                description_md: project.description_md,
                started_on: project.started_on,
                due_on: project.due_on,
              });
              setEditOpen(true);
            }}
          >
            编辑
          </Button>
          <Button danger onClick={removeProject}>
            删除项目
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

      <Row gutter={16}>
        <Col span={6}>
          <Card size="small">
            <Statistic title="进度" value={project.progress} suffix="%" />
            <Progress percent={project.progress} strokeColor={progressColor(project.progress)} />
          </Card>
        </Col>
        <Col span={6}>
          <Card size="small">
            <Statistic
              title="任务"
              value={project.counts.items_done}
              suffix={`/ ${project.counts.items_total}`}
            />
            <Typography.Text type="secondary">
              进行中 {project.counts.items_doing} · 阻塞 {project.counts.items_blocked} · 逾期{" "}
              {project.counts.items_overdue}
            </Typography.Text>
          </Card>
        </Col>
        <Col span={6}>
          <Card size="small">
            <Statistic title="关联资料" value={project.counts.links_total} />
            <Typography.Text type="secondary">项目级 + 任务交付物</Typography.Text>
          </Card>
        </Col>
        <Col span={6}>
          <Card size="small">
            <Statistic title="关联笔记" value={project.counts.note_count} />
            <Typography.Text type="secondary">日志 {project.counts.log_count} 条</Typography.Text>
          </Card>
        </Col>
      </Row>

      <Card>
        <Tabs
          items={[
            {
              key: "overview",
              label: "概览",
              children: (
                <Space direction="vertical" size={16} style={{ width: "100%" }}>
                  <Descriptions column={2} size="small">
                    <Descriptions.Item label="周期" span={2}>
                      {cycleLabel(project.started_on, project.due_on)}
                    </Descriptions.Item>
                    <Descriptions.Item label="阶段目标" span={2}>
                      {project.goal || "未填写"}
                    </Descriptions.Item>
                    <Descriptions.Item label="更新时间" span={2}>
                      {formatDateTime(project.updated_at)}
                    </Descriptions.Item>
                  </Descriptions>
                  {project.description_md ? (
                    <Typography.Paragraph style={{ whiteSpace: "pre-wrap", marginBottom: 0 }}>
                      {project.description_md}
                    </Typography.Paragraph>
                  ) : null}
                  <Space style={{ width: "100%", justifyContent: "space-between" }}>
                    <Typography.Title level={5} style={{ margin: 0 }}>
                      最近工作日志
                    </Typography.Title>
                    <Button icon={<PlusOutlined />} size="small" onClick={() => setLogOpen(true)}>
                      记一条
                    </Button>
                  </Space>
                  {logs.length === 0 ? (
                    <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="还没有工作日志" />
                  ) : (
                    <Space direction="vertical" size={8} style={{ width: "100%" }}>
                      {logs.map((log) => (
                        <Card key={log.id} size="small">
                          <Space direction="vertical" size={2} style={{ width: "100%" }}>
                            <Space>
                              <Tag>{log.log_date}</Tag>
                              {log.item_id ? <Tag color="blue">{itemName(log.item_id)}</Tag> : null}
                            </Space>
                            <Typography.Text>{log.summary}</Typography.Text>
                          </Space>
                        </Card>
                      ))}
                    </Space>
                  )}
                </Space>
              ),
            },
            {
              key: "items",
              label: `任务（${items.length}）`,
              children: (
                <Space direction="vertical" size={12} style={{ width: "100%" }}>
                  <Space style={{ width: "100%", justifyContent: "flex-end" }}>
                    <Button type="primary" icon={<PlusOutlined />} onClick={() => setItemOpen(true)}>
                      新建任务
                    </Button>
                  </Space>
                  <Table<WorkItem>
                    size="small"
                    rowKey="id"
                    dataSource={items}
                    pagination={false}
                    scroll={{ x: 860 }}
                    locale={{ emptyText: <Empty description="还没有任务" /> }}
                    columns={[
                      {
                        title: "任务",
                        dataIndex: "title",
                        render: (value: string, record) => (
                          <Space size={6}>
                            <Typography.Text>{value}</Typography.Text>
                            {record.overdue ? <Tag color="red">逾期</Tag> : null}
                          </Space>
                        ),
                      },
                      {
                        title: "优先级",
                        dataIndex: "priority",
                        width: 80,
                        render: (value: string) => PRIORITY_LABELS[value] ?? value,
                      },
                      {
                        title: "截止日",
                        width: 150,
                        render: (_, record) => (
                          <Typography.Text type={record.overdue ? "danger" : undefined}>
                            {dueLabel(record.due_on, record.overdue)}
                          </Typography.Text>
                        ),
                      },
                      {
                        title: "状态",
                        width: 130,
                        render: (_, record) => (
                          <Select
                            size="small"
                            value={record.status}
                            options={ITEM_STATUS_OPTIONS}
                            style={{ width: 110 }}
                            onChange={(value) => void changeItemStatus(record, value)}
                          />
                        ),
                      },
                      {
                        title: "更新时间",
                        dataIndex: "updated_at",
                        width: 170,
                        render: (value: string) => formatDateTime(value),
                      },
                    ]}
                  />
                </Space>
              ),
            },
            {
              key: "links",
              label: `资料（${links.length}）`,
              children: (
                <Space direction="vertical" size={16} style={{ width: "100%" }}>
                  <Space style={{ width: "100%", justifyContent: "flex-end" }}>
                    <Button
                      type="primary"
                      icon={<PlusOutlined />}
                      onClick={() => {
                        setLinkOpen(true);
                        void searchTargets("");
                      }}
                    >
                      添加引用
                    </Button>
                  </Space>
                  <Card size="small" title="项目级引用">
                    {renderLinkTable(linkRows(links, "project"))}
                  </Card>
                  <Card size="small" title="任务交付物">
                    {renderLinkTable(linkRows(links, "item"))}
                  </Card>
                </Space>
              ),
            },
            {
              key: "notes",
              label: `笔记（${noteLinks.length}）`,
              children: renderLinkTable(noteLinks),
            },
          ]}
        />
      </Card>

      <Modal
        title="新建任务"
        open={itemOpen}
        onCancel={() => setItemOpen(false)}
        onOk={() => void submitItem()}
        confirmLoading={submitting}
        okText="创建"
        destroyOnHidden
      >
        <Form form={itemForm} layout="vertical" initialValues={{ priority: "medium" }}>
          <Form.Item name="title" label="任务标题" rules={[{ required: true, message: "请输入标题" }]}>
            <Input maxLength={200} />
          </Form.Item>
          <Form.Item name="description_md" label="说明（Markdown）">
            <TextArea rows={3} />
          </Form.Item>
          <Space size={12}>
            <Form.Item name="priority" label="优先级">
              <Select
                style={{ width: 120 }}
                options={Object.entries(PRIORITY_LABELS).map(([value, label]) => ({ value, label }))}
              />
            </Form.Item>
            <Form.Item name="due_on" label="截止日期">
              <Input type="date" style={{ width: 160 }} />
            </Form.Item>
          </Space>
        </Form>
      </Modal>

      <Modal
        title="记录工作日志"
        open={logOpen}
        onCancel={() => setLogOpen(false)}
        onOk={() => void submitLog()}
        confirmLoading={submitting}
        okText="保存"
        destroyOnHidden
      >
        <Form form={logForm} layout="vertical">
          <Form.Item name="log_date" label="日期">
            <Input type="date" style={{ width: 180 }} />
          </Form.Item>
          <Form.Item name="item_id" label="关联任务（可选）">
            <Select
              allowClear
              options={items.map((item) => ({ value: item.id, label: item.title }))}
              placeholder="不一定关联具体任务"
            />
          </Form.Item>
          <Form.Item name="summary" label="今天做了什么" rules={[{ required: true, message: "请输入内容" }]}>
            <TextArea rows={4} maxLength={4000} showCount />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title="编辑项目"
        open={editOpen}
        onCancel={() => setEditOpen(false)}
        onOk={() => void submitEdit()}
        confirmLoading={submitting}
        okText="保存"
        destroyOnHidden
      >
        <Form form={editForm} layout="vertical">
          <Form.Item name="name" label="项目名" rules={[{ required: true, message: "请输入项目名" }]}>
            <Input maxLength={128} />
          </Form.Item>
          <Form.Item name="goal" label="一句话目标">
            <Input maxLength={500} />
          </Form.Item>
          <Form.Item name="description_md" label="说明">
            <TextArea rows={3} />
          </Form.Item>
          <Space size={12}>
            <Form.Item name="started_on" label="开始日期">
              <Input type="date" style={{ width: 160 }} />
            </Form.Item>
            <Form.Item name="due_on" label="截止日期">
              <Input type="date" style={{ width: 160 }} />
            </Form.Item>
          </Space>
        </Form>
      </Modal>

      <Modal
        title="添加引用"
        open={linkOpen}
        onCancel={() => setLinkOpen(false)}
        onOk={() => void submitLink()}
        confirmLoading={submitting}
        okText="添加"
        destroyOnHidden
      >
        <Space direction="vertical" size={12} style={{ width: "100%" }}>
          <Radio.Group
            value={targetType}
            onChange={(event) => {
              setTargetType(event.target.value as WorkLinkTargetType);
              setTargetId("");
              setTargetOptions([]);
              setJobId("");
              setArtifacts([]);
              void searchTargets("");
            }}
            optionType="button"
            options={Object.entries(TARGET_LABELS).map(([value, label]) => ({ value, label }))}
          />
          {targetType === "artifact" ? (
            <Select
              value={jobId || undefined}
              placeholder="先选择执行任务"
              style={{ width: "100%" }}
              onChange={(value) => void loadArtifacts(value)}
              options={jobs.map((job) => ({
                value: job.id,
                label: `${job.tool_name} · ${job.status} · ${job.id.slice(0, 8)}`,
              }))}
              onDropdownVisibleChange={(open) => {
                if (open && jobs.length === 0) {
                  void searchTargets("");
                }
              }}
            />
          ) : null}
          <Select
            showSearch
            value={targetId || undefined}
            placeholder={`搜索${TARGET_LABELS[targetType]}`}
            filterOption={false}
            style={{ width: "100%" }}
            onSearch={(value) => {
              if (targetType !== "artifact") {
                void searchTargets(value);
              }
            }}
            onChange={setTargetId}
            options={
              targetType === "artifact"
                ? artifacts.map((artifact) => ({ value: artifact.id, label: artifact.name }))
                : targetOptions
            }
          />
          <Form form={linkForm} layout="vertical">
            <Form.Item name="note" label="用途备注">
              <Input maxLength={255} placeholder="例如：原始固件样本 / 参考手册" />
            </Form.Item>
          </Form>
        </Space>
      </Modal>
    </Space>
  );
}
