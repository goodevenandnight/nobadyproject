"use client";

import { PlusOutlined, ReloadOutlined } from "@ant-design/icons";
import {
  Alert,
  Button,
  Card,
  Col,
  Empty,
  Form,
  Input,
  Modal,
  Progress,
  Row,
  Select,
  Space,
  Statistic,
  Switch,
  Table,
  Tabs,
  Tag,
  Typography,
} from "antd";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { WorkStatusTag } from "@/components/WorkStatusTag";
import { api, describeError } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import type { WorkItem, WorkLog, WorkProject, WorkSummary } from "@/lib/types";
import {
  ITEM_STATUS_OPTIONS,
  PROJECT_STATUS_LABELS,
  PROJECT_TYPE_LABELS,
  PRIORITY_LABELS,
  cycleLabel,
  dueLabel,
  progressColor,
  statusLabel,
} from "@/lib/work";

const { TextArea } = Input;
const { Search } = Input;

const PROJECT_TYPE_OPTIONS = Object.entries(PROJECT_TYPE_LABELS).map(([value, label]) => ({
  value,
  label,
}));
const PROJECT_STATUS_OPTIONS = Object.entries(PROJECT_STATUS_LABELS).map(([value, label]) => ({
  value,
  label,
}));

export default function WorkPage() {
  const router = useRouter();
  const [summary, setSummary] = useState<WorkSummary | null>(null);
  const [projects, setProjects] = useState<WorkProject[]>([]);
  const [projectTotal, setProjectTotal] = useState(0);
  const [items, setItems] = useState<WorkItem[]>([]);
  const [itemTotal, setItemTotal] = useState(0);
  const [logs, setLogs] = useState<WorkLog[]>([]);
  const [logTotal, setLogTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [tab, setTab] = useState("projects");

  const [projectQuery, setProjectQuery] = useState("");
  const [projectStatus, setProjectStatus] = useState("");
  const [itemStatus, setItemStatus] = useState("");
  const [itemQuery, setItemQuery] = useState("");
  const [overdueOnly, setOverdueOnly] = useState(false);
  const [logProject, setLogProject] = useState("");
  const [page, setPage] = useState(1);
  const pageSize = 10;

  const [projectOpen, setProjectOpen] = useState(false);
  const [itemOpen, setItemOpen] = useState(false);
  const [logOpen, setLogOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [projectForm] = Form.useForm();
  const [itemForm] = Form.useForm();
  const [logForm] = Form.useForm();

  const loadSummary = useCallback(async () => {
    try {
      setSummary(await api.workSummary());
    } catch (err) {
      setError(describeError(err));
    }
  }, []);

  const loadProjects = useCallback(async () => {
    try {
      const result = await api.listWorkProjects({
        q: projectQuery || undefined,
        status: projectStatus || undefined,
        limit: 100,
      });
      setProjects(result.items);
      setProjectTotal(result.total);
    } catch (err) {
      setError(describeError(err));
    }
  }, [projectQuery, projectStatus]);

  const loadItems = useCallback(async () => {
    try {
      const result = await api.listWorkItems({
        status: itemStatus || undefined,
        overdue: overdueOnly ? true : undefined,
        q: itemQuery || undefined,
        limit: pageSize,
        offset: (page - 1) * pageSize,
      });
      setItems(result.items);
      setItemTotal(result.total);
    } catch (err) {
      setError(describeError(err));
    }
  }, [itemStatus, overdueOnly, itemQuery, page]);

  const loadLogs = useCallback(async () => {
    try {
      const result = await api.listWorkLogs({
        project_id: logProject || undefined,
        limit: pageSize,
        offset: (page - 1) * pageSize,
      });
      setLogs(result.items);
      setLogTotal(result.total);
    } catch (err) {
      setError(describeError(err));
    }
  }, [logProject, page]);

  const loadAll = useCallback(async () => {
    setLoading(true);
    await Promise.all([loadSummary(), loadProjects()]);
    setLoading(false);
  }, [loadSummary, loadProjects]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  useEffect(() => {
    void loadProjects();
  }, [loadProjects]);

  useEffect(() => {
    if (tab === "items") {
      void loadItems();
    }
    if (tab === "logs") {
      void loadLogs();
    }
  }, [tab, loadItems, loadLogs]);

  const submitProject = async () => {
    try {
      const values = await projectForm.validateFields();
      setSubmitting(true);
      const created = await api.createWorkProject(values);
      setProjectOpen(false);
      projectForm.resetFields();
      setNotice(`已创建项目：${created.name}`);
      await loadAll();
    } catch (err) {
      if (err instanceof Error && err.name === "ValidationError") {
        return;
      }
      setError(describeError(err));
    } finally {
      setSubmitting(false);
    }
  };

  const submitItem = async () => {
    try {
      const values = await itemForm.validateFields();
      setSubmitting(true);
      await api.createWorkItem(values.project_id, {
        title: values.title,
        description_md: values.description_md,
        priority: values.priority,
        due_on: values.due_on,
      });
      setItemOpen(false);
      itemForm.resetFields();
      setNotice("任务已创建");
      await Promise.all([loadItems(), loadSummary()]);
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
      await api.createWorkLog(values);
      setLogOpen(false);
      logForm.resetFields();
      setNotice("工作日志已记录");
      await Promise.all([loadLogs(), loadProjects(), loadSummary()]);
    } catch (err) {
      if (err instanceof Error && err.name === "ValidationError") {
        return;
      }
      setError(describeError(err));
    } finally {
      setSubmitting(false);
    }
  };

  const changeItemStatus = async (item: WorkItem, status: string) => {
    try {
      await api.updateWorkItem(item.id, { status });
      setNotice(`任务「${item.title}」状态已更新`);
      await Promise.all([loadItems(), loadSummary(), loadProjects()]);
    } catch (err) {
      setError(describeError(err));
    }
  };

  const removeItem = async (item: WorkItem) => {
    Modal.confirm({
      title: "删除任务",
      content: `确认删除「${item.title}」？其交付物引用会一并删除，工作日志会保留。`,
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api.deleteWorkItem(item.id);
          setNotice("任务已删除");
          await Promise.all([loadItems(), loadSummary(), loadProjects()]);
        } catch (err) {
          setError(describeError(err));
        }
      },
    });
  };

  const projectOptions = projects.map((project) => ({
    value: project.id,
    label: project.name,
  }));

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
        <Space direction="vertical" size={0}>
          <Typography.Title level={4} style={{ marginBottom: 0 }}>
            工作中心
          </Typography.Title>
          <Typography.Text type="secondary">
            记录「做什么、做到哪、产出了什么」：项目 / 任务 / 工作日志 / 交付物引用。
          </Typography.Text>
        </Space>
        <Space>
          <Button icon={<ReloadOutlined />} onClick={() => void loadAll()} loading={loading}>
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
            <Statistic title="进行中项目" value={summary?.active_projects ?? 0} />
          </Card>
        </Col>
        <Col span={6}>
          <Card size="small">
            <Statistic title="已完成任务" value={summary?.items_done ?? 0} />
          </Card>
        </Col>
        <Col span={6}>
          <Card size="small">
            <Statistic
              title="逾期任务"
              value={summary?.items_overdue ?? 0}
              valueStyle={{ color: (summary?.items_overdue ?? 0) > 0 ? "#cf1322" : undefined }}
            />
          </Card>
        </Col>
        <Col span={6}>
          <Card size="small">
            <Statistic title="引用总数" value={summary?.links_total ?? 0} />
          </Card>
        </Col>
      </Row>

      <Card>
        <Tabs
          activeKey={tab}
          onChange={(key) => {
            setTab(key);
            setPage(1);
          }}
          items={[
            {
              key: "projects",
              label: `项目（${projectTotal}）`,
              children: (
                <Space direction="vertical" size={12} style={{ width: "100%" }}>
                  <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
                    <Space wrap>
                      <Search
                        placeholder="搜索项目名 / 目标 / 说明"
                        allowClear
                        enterButton
                        style={{ width: 280 }}
                        onSearch={(value) => setProjectQuery(value.trim())}
                      />
                      <Select
                        value={projectStatus}
                        options={[{ value: "", label: "全部状态" }, ...PROJECT_STATUS_OPTIONS]}
                        style={{ width: 140 }}
                        onChange={setProjectStatus}
                      />
                    </Space>
                    <Button
                      type="primary"
                      icon={<PlusOutlined />}
                      onClick={() => setProjectOpen(true)}
                    >
                      新建项目
                    </Button>
                  </Space>
                  <Table<WorkProject>
                    size="small"
                    rowKey="id"
                    loading={loading}
                    dataSource={projects}
                    pagination={false}
                    scroll={{ x: 1120 }}
                    locale={{ emptyText: <Empty description="还没有项目，先建一个" /> }}
                    columns={[
                      {
                        title: "名称",
                        dataIndex: "name",
                        width: 220,
                        render: (value: string, record) => (
                          <Link href={`/work/projects/${record.id}`}>{value}</Link>
                        ),
                      },
                      {
                        title: "类型",
                        dataIndex: "type",
                        width: 90,
                        render: (value: string) => <Tag>{PROJECT_TYPE_LABELS[value] ?? value}</Tag>,
                      },
                      {
                        title: "状态",
                        dataIndex: "status",
                        width: 100,
                        render: (value: string) => <WorkStatusTag status={value} kind="project" />,
                      },
                      {
                        title: "进度",
                        dataIndex: "progress",
                        width: 160,
                        render: (value: number, record) => (
                          <Space size={8}>
                            <Progress
                              percent={value}
                              size="small"
                              strokeColor={progressColor(value)}
                              style={{ width: 90, marginBottom: 0 }}
                            />
                            <Typography.Text type="secondary">
                              {record.counts.items_done}/{record.counts.items_total}
                            </Typography.Text>
                          </Space>
                        ),
                      },
                      {
                        title: "资料/笔记",
                        width: 100,
                        render: (_, record) => (
                          <Typography.Text>
                            {record.counts.links_total}/{record.counts.note_count}
                          </Typography.Text>
                        ),
                      },
                      {
                        title: "周期",
                        width: 200,
                        render: (_, record) => (
                          <Typography.Text type="secondary">
                            {cycleLabel(record.started_on, record.due_on)}
                          </Typography.Text>
                        ),
                      },
                      {
                        title: "更新时间",
                        dataIndex: "updated_at",
                        width: 170,
                        render: (value: string) => formatDateTime(value),
                      },
                      {
                        title: "操作",
                        width: 90,
                        render: (_, record) => (
                          <Button
                            type="link"
                            size="small"
                            onClick={() => router.push(`/work/projects/${record.id}`)}
                          >
                            详情
                          </Button>
                        ),
                      },
                    ]}
                  />
                </Space>
              ),
            },
            {
              key: "items",
              label: `任务（${itemTotal}）`,
              children: (
                <Space direction="vertical" size={12} style={{ width: "100%" }}>
                  <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
                    <Space wrap>
                      <Search
                        placeholder="搜索任务标题 / 说明"
                        allowClear
                        enterButton
                        style={{ width: 240 }}
                        onSearch={(value) => {
                          setItemQuery(value.trim());
                          setPage(1);
                        }}
                      />
                      <Select
                        value={itemStatus}
                        options={[{ value: "", label: "全部状态" }, ...ITEM_STATUS_OPTIONS]}
                        style={{ width: 140 }}
                        onChange={(value) => {
                          setItemStatus(value);
                          setPage(1);
                        }}
                      />
                      <Space size={6}>
                        <Switch
                          checked={overdueOnly}
                          onChange={(checked) => {
                            setOverdueOnly(checked);
                            setPage(1);
                          }}
                        />
                        <Typography.Text>只看逾期</Typography.Text>
                      </Space>
                    </Space>
                    <Button type="primary" icon={<PlusOutlined />} onClick={() => setItemOpen(true)}>
                      新建任务
                    </Button>
                  </Space>
                  <Table<WorkItem>
                    size="small"
                    rowKey="id"
                    loading={loading}
                    dataSource={items}
                    scroll={{ x: 1040 }}
                    pagination={{
                      current: page,
                      pageSize,
                      total: itemTotal,
                      showSizeChanger: false,
                      onChange: setPage,
                    }}
                    locale={{ emptyText: <Empty description="没有符合条件的任务" /> }}
                    columns={[
                      {
                        title: "任务",
                        dataIndex: "title",
                        render: (value: string, record) => (
                          <Space size={6}>
                            <Link href={`/work/projects/${record.project_id}`}>{value}</Link>
                            {record.overdue ? <Tag color="red">逾期</Tag> : null}
                          </Space>
                        ),
                      },
                      {
                        title: "项目",
                        dataIndex: "project_name",
                        width: 180,
                        render: (value: string, record) => (
                          <Link href={`/work/projects/${record.project_id}`}>{value}</Link>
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
                      {
                        title: "操作",
                        width: 80,
                        render: (_, record) => (
                          <Button danger type="link" size="small" onClick={() => void removeItem(record)}>
                            删除
                          </Button>
                        ),
                      },
                    ]}
                  />
                </Space>
              ),
            },
            {
              key: "logs",
              label: `工作日志（${logTotal}）`,
              children: (
                <Space direction="vertical" size={12} style={{ width: "100%" }}>
                  <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
                    <Select
                      value={logProject}
                      options={[{ value: "", label: "全部项目" }, ...projectOptions]}
                      style={{ width: 260 }}
                      onChange={(value) => {
                        setLogProject(value);
                        setPage(1);
                      }}
                      showSearch
                      optionFilterProp="label"
                    />
                    <Button type="primary" icon={<PlusOutlined />} onClick={() => setLogOpen(true)}>
                      记一条日志
                    </Button>
                  </Space>
                  <Table<WorkLog>
                    size="small"
                    rowKey="id"
                    loading={loading}
                    dataSource={logs}
                    scroll={{ x: 880 }}
                    pagination={{
                      current: page,
                      pageSize,
                      total: logTotal,
                      showSizeChanger: false,
                      onChange: setPage,
                    }}
                    locale={{ emptyText: <Empty description="还没有工作日志" /> }}
                    columns={[
                      { title: "日期", dataIndex: "log_date", width: 120 },
                      {
                        title: "项目",
                        width: 200,
                        render: (_, record) => {
                          const project = projects.find((row) => row.id === record.project_id);
                          return project ? (
                            <Link href={`/work/projects/${project.id}`}>{project.name}</Link>
                          ) : (
                            <Typography.Text type="secondary">-</Typography.Text>
                          );
                        },
                      },
                      { title: "内容", dataIndex: "summary" },
                      {
                        title: "记录时间",
                        dataIndex: "created_at",
                        width: 170,
                        render: (value: string) => formatDateTime(value),
                      },
                    ]}
                  />
                </Space>
              ),
            },
          ]}
        />
      </Card>

      <Modal
        title="新建项目"
        open={projectOpen}
        onCancel={() => setProjectOpen(false)}
        onOk={() => void submitProject()}
        confirmLoading={submitting}
        okText="创建"
        destroyOnHidden
      >
        <Form form={projectForm} layout="vertical" initialValues={{ type: "other" }}>
          <Form.Item name="name" label="项目名" rules={[{ required: true, message: "请输入项目名" }]}>
            <Input maxLength={128} placeholder="例如：IPC 摄像头固件审计" />
          </Form.Item>
          <Form.Item name="type" label="类型">
            <Select options={PROJECT_TYPE_OPTIONS} />
          </Form.Item>
          <Form.Item name="goal" label="一句话目标">
            <Input maxLength={500} />
          </Form.Item>
          <Form.Item name="description_md" label="说明（Markdown）">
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
        title="新建任务"
        open={itemOpen}
        onCancel={() => setItemOpen(false)}
        onOk={() => void submitItem()}
        confirmLoading={submitting}
        okText="创建"
        destroyOnHidden
      >
        <Form form={itemForm} layout="vertical" initialValues={{ priority: "medium" }}>
          <Form.Item
            name="project_id"
            label="所属项目"
            rules={[{ required: true, message: "请选择项目" }]}
          >
            <Select
              options={projectOptions}
              showSearch
              optionFilterProp="label"
              placeholder="选择项目"
            />
          </Form.Item>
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
          <Form.Item name="project_id" label="项目" rules={[{ required: true, message: "请选择项目" }]}>
            <Select options={projectOptions} showSearch optionFilterProp="label" />
          </Form.Item>
          <Form.Item name="log_date" label="日期">
            <Input type="date" style={{ width: 180 }} />
          </Form.Item>
          <Form.Item name="summary" label="今天做了什么" rules={[{ required: true, message: "请输入内容" }]}>
            <TextArea rows={4} maxLength={4000} showCount />
          </Form.Item>
        </Form>
      </Modal>

      <Typography.Text type="secondary">
        提示：刷新页面后统计与进度实时计算；状态流转：{statusLabel(PROJECT_STATUS_LABELS, "active")} ⇄{" "}
        {statusLabel(PROJECT_STATUS_LABELS, "completed")}，任务 todo → doing → done。
      </Typography.Text>
    </Space>
  );
}
