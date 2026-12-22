"use client";

import {
  ApiOutlined,
  AppstoreOutlined,
  BookOutlined,
  FolderOpenOutlined,
  HistoryOutlined,
  LinkOutlined,
  LogoutOutlined,
  ProjectOutlined,
  UserOutlined,
} from "@ant-design/icons";
import { Button, Layout, Menu, Space, Spin, Tag, Typography } from "antd";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";

import { api } from "@/lib/api";
import type { User } from "@/lib/types";

const { Header, Sider, Content } = Layout;

const NAV_ITEMS = [
  { key: "/toolbox", icon: <AppstoreOutlined />, label: "工具箱" },
  { key: "/jobs", icon: <HistoryOutlined />, label: "执行任务" },
  { key: "/work", icon: <ProjectOutlined />, label: "工作中心" },
  { key: "/library", icon: <FolderOpenOutlined />, label: "资料库" },
  { key: "/knowledge", icon: <BookOutlined />, label: "知识库" },
  { key: "/extensions", icon: <ApiOutlined />, label: "扩展中心" },
  { key: "/blog", icon: <LinkOutlined />, label: "博客" },
];

export default function ConsoleLayout({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const [user, setUser] = useState<User | null>(null);
  const [checked, setChecked] = useState(false);

  useEffect(() => {
    let alive = true;
    api
      .me()
      .then((current) => {
        if (alive) {
          setUser(current);
          setChecked(true);
        }
      })
      .catch(() => {
        if (alive) {
          setChecked(true);
          router.replace("/login");
        }
      });
    return () => {
      alive = false;
    };
  }, [router]);

  const selectedKey = useMemo(() => {
    const matched = NAV_ITEMS.find((item) => pathname.startsWith(item.key));
    return matched?.key ?? "/toolbox";
  }, [pathname]);

  const currentTitle = NAV_ITEMS.find((item) => item.key === selectedKey)?.label ?? "工作台";

  const onLogout = async () => {
    try {
      await api.logout();
    } finally {
      router.replace("/login");
    }
  };

  if (!checked) {
    return (
      <div
        style={{
          minHeight: "100vh",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
        }}
      >
        <Space direction="vertical" align="center" size={12}>
          <Spin size="large" />
          <Typography.Text type="secondary">加载会话中…</Typography.Text>
        </Space>
      </div>
    );
  }

  if (!user) {
    return null;
  }

  return (
    <Layout style={{ minHeight: "100vh" }}>
      <Sider width={208} theme="light" breakpoint="lg" collapsedWidth={64}>
        <Link href="/toolbox" style={{ textDecoration: "none" }}>
          <div className="console-sider-brand">
            <span className="dot" />
            <Typography.Text strong>nobady</Typography.Text>
            <Tag color="blue" style={{ marginLeft: "auto" }}>
              P2
            </Tag>
          </div>
        </Link>
        <Menu
          mode="inline"
          selectedKeys={[selectedKey]}
          items={NAV_ITEMS}
          onClick={({ key }) => router.push(key)}
          style={{ borderInlineEnd: "none", paddingTop: 8 }}
        />
      </Sider>

      <Layout>
        <Header className="console-header">
          <Typography.Title level={5} style={{ margin: 0 }}>
            {currentTitle}
          </Typography.Title>
          <Space size="middle">
            <Space size={4}>
              <UserOutlined />
              <Typography.Text>{user.username}</Typography.Text>
            </Space>
            <Button icon={<LogoutOutlined />} onClick={onLogout}>
              退出
            </Button>
          </Space>
        </Header>
        <Content className="console-content">{children}</Content>
      </Layout>
    </Layout>
  );
}
