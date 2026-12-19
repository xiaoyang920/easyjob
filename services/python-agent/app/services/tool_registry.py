import logging

from langchain_core.tools import BaseTool

from app.clients.mcp_client import mcp_manager
from app.tools.article_tool import search_articles_by_knn, search_articles
from app.tools.public_queries import PUBLIC_QUERIES, PublicQuery, check_reserved_names
from app.tools.web_search import web_search, read_webpage
from app.services.tool_recovery import ToolPolicy

log = logging.getLogger(__name__)

class ToolRegistry:
    """
       工具注册中心

       用法:
           registry = ToolRegistry()
           registry.refresh()  # 刷新 MCP 工具
           tools = registry.get_tools(["search_articles", "web_search", "mcp_xxx"])
       """
    def __init__(self):
        self._local_tools: dict[str, BaseTool] = {
            "search_articles": search_articles,
            "search_articles_by_knn": search_articles_by_knn,
            "web_search": web_search,
            "read_webpage": read_webpage,
        }
        check_reserved_names(self._local_tools)
        self._local_tools.update({name: query.tool for name, query in PUBLIC_QUERIES.items()
                                  if isinstance(query, PublicQuery)})
        self._mcp_tools: dict[str, BaseTool] = {}
    def refresh(self):
        """从 MCP Manager 刷新工具列表"""
        mcp_tools = mcp_manager.get_tools()
        self._mcp_tools = {t.name: t for t in mcp_tools}
        log.info(
            "工具注册中心：本地%d+MCP%d = 总计%d",
            len(self._local_tools),
            len(self._mcp_tools),
            len(self._local_tools) + len(self._mcp_tools),
        )
    def get_all_tools(self)-> list[BaseTool]:
        """获取全部工具"""
        return list(self._local_tools.values()) + list(self._mcp_tools.values())
    def is_registered(self, name: str) -> bool:
        return name in self._local_tools or name in self._mcp_tools

    def main_catalog(self):
        from app.services.main_tools import MAIN_TOOLS
        return [{'name': name, 'description': spec.label, 'capability': spec.capability,
                 'read_only': name not in ('browser_scroll', 'browser_click', 'browser_press', 'browser_keypress', 'browser_fill',
                                           'browser_visual_click', 'browser_open', 'browser_switch')}
                for name, spec in MAIN_TOOLS.items()]

    def get_local_tool(self, name: str) -> BaseTool:
        """Main's trusted adapters never resolve MCP aliases over local names."""
        return self._local_tools[name]

    def main_tool(self, name: str):
        from app.services.main_tools import MAIN_TOOLS
        if name not in MAIN_TOOLS:
            raise ValueError('工具未注册或不允许 Main 调用')
        return MAIN_TOOLS[name]

    def policy_for(self, tool: BaseTool) -> ToolPolicy | None:
        # Identity matters: an MCP tool shadowing a local name cannot inherit
        # the local tool's read-only policy. MCP annotations alone grant nothing.
        if self._local_tools.get(tool.name) is not tool:
            return None
        if isinstance(query := PUBLIC_QUERIES.get(tool.name), PublicQuery):
            return ToolPolicy(read_only=True, capability=query.capability) if query.tool is tool else None
        if tool.name not in ('search_articles', 'search_articles_by_knn', 'web_search', 'read_webpage'):
            return None
        return ToolPolicy(read_only=True, capability='web_search' if tool.name in ('web_search', 'read_webpage') else 'platform_read')
    def get_tools(self,name: list[str])-> list[BaseTool]:
        """按名称获取指定工具"""
        merged = {**self._local_tools, **self._mcp_tools}
        return [merged[n] for n in name if n in merged]
    def get_tool_descriptions(self)->str:
        """生成工具描述文本，注入给 Planner 做决策"""
        lines = []
        for name, tool in {**self._local_tools, **self._mcp_tools}.items():
            desc = tool.description.split("\n")[0] if tool.description else "无描述"
            lines.append(f"- {name}: {desc}")
        return "\n".join(lines)

tool_registry = ToolRegistry()
