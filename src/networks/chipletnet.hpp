#pragma once
#include "network.hpp"
#include "chiplet/d2d_adapter.hpp"
#include "chiplet/ucie.hpp"
#include <string>
#include <vector>
#include <map> // 新增 map 用于存储连接关系

// 前向声明路由函数
void chiplet_hierarchical(const Router *r, const Flit *f, int in_channel, OutputSet *outputs, bool inject);

class ChipletNet : public Network {
  // 声明路由函数为友元函数，使其可以访问私有成员
  friend void chiplet_hierarchical(const Router *r, const Flit *f, int in_channel, OutputSet *outputs, bool inject);
  friend int pick_gateway_router_id(ChipletNet* net, int chiplet, int dx, int dy);

public:
  ChipletNet(const Configuration &config, const std::string &name);
  ~ChipletNet() override;

  static void RegisterRoutingFunctions();
  void DisplayD2DStats(std::ostream & os) const;

protected:
  void _ComputeSize(const Configuration &config) override;
  void _BuildNet(const Configuration &config) override;

private:
  struct ChipletDescription {
    int id = -1;
    std::string name;
    int coord_x = -1;
    int coord_y = -1;
    int mesh_size_x = 0;
    int mesh_size_y = 0;
    int nodes_per_router = 1;
    std::string routing = "xy";
    int router_base = 0;
    int router_count = 0;
    int node_base = 0;
    int node_count = 0;
    std::map<int, int> neighbor_gateway_router;
  };

  struct ChipletLink {
    int src_chiplet = -1;
    int src_x = 0;
    int src_y = 0;
    int dst_chiplet = -1;
    int dst_x = 0;
    int dst_y = 0;
    int latency = 1;
  };

  bool _use_explicit_chiplet_files;
  std::string _chiplet_inter_routing;
  int _num_chiplets;
  int _mesh_size_x;
  int _mesh_size_y;
  int _nodes_per_router;
  int _selected_boundary_per_side;
  
  int _cross_channel_counter;

  std::vector<D2DAdapter *> _d2d_adapters;
  std::vector<UciePhyBeatChannel *> _ucie_data_channels;
  std::vector<UcieFlowControlChannel *> _ucie_flow_control_channels;
  std::vector<ChipletDescription> _chiplets;
  std::vector<ChipletLink> _chiplet_links;
  std::vector<std::map<int, int> > _chiplet_next_hop;

   struct RouterInfo {
    int id = -1;
    int chiplet = -1;
    int x = 0, y = 0;
    int chiplet_mesh_x = 0;
    int chiplet_mesh_y = 0;
    int nodes_per_router = 1;

    // === 你想要的“boundary”语义：只把 gateway 视为 boundary ===
    bool is_boundary = false;           // 等价于 is_gateway（为了兼容你原字段语义）
    bool is_selected_boundary = false;  // 等价于 is_gateway

    // 这个 router 需要连到多少个邻居 chiplet（跨片输出端口数）
    int gateway_degree = 0;

    // === 端口映射：关键 ===
    // 这些端口号必须与 AddOutputChannel 的添加顺序一致
    int port_right = -1;
    int port_left  = -1;
    int port_up    = -1;
    int port_down  = -1;

    int mesh_out_degree = 0;       // 该 router 实际 mesh 输出端口数（2/3/4）
    int eject_port_base = 0;       // = mesh_out_degree
    int inter_port_base = 0;       // = mesh_out_degree + nodes_per_router
    int inter_count = 0;           // 已分配跨片输出端口数（用于计算下一条跨片端口号）

    // Key: peer chiplet id, Value: 本地 out_port index（跨片输出端口号）
    std::map<int, int> connected_chiplets;
  };
  
  std::vector<RouterInfo> _routers_info;
  std::vector<std::pair<int, int>> _chiplet_coords;
  std::vector<std::string> _chiplet_routing_algorithms; // 存储每个 chiplet 的路由算法
  
  // 添加缺失的成员变量
  std::vector<int> _router_radix; // 存储每个路由器的端口数量
  std::map<std::pair<int, int>, int> _coord2chiplet; // 芯片坐标到芯片ID的映射
  int _chiplet_grid_w; // 芯片网格的宽度
  
  int getRouterID(int chiplet, int x, int y) const;
  int getNodeID(int chiplet, int router_x, int router_y, int node_idx) const;
  int getRouterFromNodeID(int node_id) const;
  int getNodeLocalIndex(int node_id) const;
  const ChipletDescription & getChipletDescription(int chiplet) const;
  ChipletDescription & getChipletDescription(int chiplet);
  std::string getChipletLocalRoutingAlgo(int chiplet) const;
  int getChipletNextHop(int cur_chiplet, int dst_chiplet) const;
  int getGatewayRouterForNeighbor(int chiplet, int next_hop_chiplet) const;
  int getBoundaryTargetRouter(int cur_chiplet, int dst_chiplet) const;
  
  void connectMeshRouters(int chiplet, int router_id, int x, int y);
  void connectSelectedBoundary(int local_router_id, int peer_router_id, int latency);
  void connectChipletsInMesh();
  void connectChipletsExplicit();
  void buildExplicitChipletRoutes();
  void loadExplicitChipletDescriptions(const Configuration &config);
  void loadExplicitChipletLinks(const Configuration &config);

  // gateway 选择：对某个 chiplet，给某个方向（dx,dy）挑一个唯一 router
  int pickGatewayRouterID(int chiplet, int dx, int dy) const;

  // 邻居 chiplet 查询（基于 chiplet grid 坐标+反查）
  int getNeighborChiplet(int chiplet_id, int dx, int dy) const;
  // 辅助查找函数
  int GetChipletFromRouterID(int router_id) const;
  int GetChipletFromNodeID(int node_id) const;
  int GetRouterXFromID(int router_id) const;
  int GetRouterYFromID(int router_id) const;
  RouterInfo& GetRouterInfoModifiable(int router_id); // 可修改版本
  const RouterInfo& GetRouterInfo(int router_id) const; // 只读版本
};
