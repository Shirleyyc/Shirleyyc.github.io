#include "chipletnet.hpp"
#include "booksim.hpp"
#include "routefunc.hpp"

#include <sstream>
#include <cassert>
#include <cmath>
#include <iostream>
#include <algorithm>
#include <fstream>
#include <queue>
#include <limits>

using std::cout;
using std::endl;

static ChipletNet* g_chiplet_net = nullptr;

namespace {

int GetConfigIntOrDefault(const std::string & field, int default_value)
{
  const Configuration * config = Configuration::GetTheConfig();
  if(!config) {
    return default_value;
  }
  const std::map<std::string, int> & values = config->GetIntMap();
  std::map<std::string, int>::const_iterator it = values.find(field);
  if(it == values.end()) {
    return default_value;
  }
  return it->second;
}

double GetConfigFloatOrDefault(const std::string & field, double default_value)
{
  const Configuration * config = Configuration::GetTheConfig();
  if(!config) {
    return default_value;
  }
  const std::map<std::string, double> & values = config->GetFloatMap();
  std::map<std::string, double>::const_iterator it = values.find(field);
  if(it == values.end()) {
    return default_value;
  }
  return it->second;
}

std::string Trim(const std::string & input)
{
  std::string::size_type begin = input.find_first_not_of(" \t\r\n");
  if(begin == std::string::npos) {
    return "";
  }
  std::string::size_type end = input.find_last_not_of(" \t\r\n");
  return input.substr(begin, end - begin + 1);
}

std::string StripComments(const std::string & line)
{
  std::string stripped = line;
  std::string::size_type pos = stripped.find("//");
  if(pos != std::string::npos) {
    stripped = stripped.substr(0, pos);
  }
  pos = stripped.find('#');
  if(pos != std::string::npos) {
    stripped = stripped.substr(0, pos);
  }
  return Trim(stripped);
}

bool ParseAssignment(const std::string & line, std::string * key, std::string * value)
{
  std::string cleaned = StripComments(line);
  if(cleaned.empty()) {
    return false;
  }
  std::string::size_type pos = cleaned.find('=');
  if(pos == std::string::npos) {
    return false;
  }
  *key = Trim(cleaned.substr(0, pos));
  *value = Trim(cleaned.substr(pos + 1));
  if(!value->empty() && ((*value)[value->size() - 1] == ';')) {
    value->erase(value->size() - 1);
    *value = Trim(*value);
  }
  return !key->empty();
}

} // namespace

// ============================================================
// Constructor / Registration
// ============================================================
ChipletNet::ChipletNet(const Configuration &config, const std::string &name)
  : Network(config, name) {
  _ComputeSize(config);
  _Alloc();
  _BuildNet(config);
  g_chiplet_net = this;
}

ChipletNet::~ChipletNet() {
  for (size_t i = 0; i < _d2d_adapters.size(); ++i) {
    delete _d2d_adapters[i];
  }
  for (size_t i = 0; i < _ucie_data_channels.size(); ++i) {
    delete _ucie_data_channels[i];
  }
  for (size_t i = 0; i < _ucie_flow_control_channels.size(); ++i) {
    delete _ucie_flow_control_channels[i];
  }
}

void ChipletNet::RegisterRoutingFunctions() {
  gRoutingFunctionMap["chiplet_hierarchical_chipletnet"] = &chiplet_hierarchical;
}

// ============================================================
// Routing function (must follow RouterInfo port mapping)
// ============================================================
void chiplet_hierarchical(const Router *r, const Flit *f, int /*in_channel*/, OutputSet *outputs, bool inject) {
  if (!g_chiplet_net) { outputs->Clear(); return; }

  // VC range
  int vcBegin = 0, vcEnd = gNumVCs - 1;
  if (f->type == Flit::READ_REQUEST) {
    vcBegin = gReadReqBeginVC; vcEnd = gReadReqEndVC;
  } else if (f->type == Flit::WRITE_REQUEST) {
    vcBegin = gWriteReqBeginVC; vcEnd = gWriteReqEndVC;
  } else if (f->type == Flit::READ_REPLY) {
    vcBegin = gReadReplyBeginVC; vcEnd = gReadReplyEndVC;
  } else if (f->type == Flit::WRITE_REPLY) {
    vcBegin = gWriteReplyBeginVC; vcEnd = gWriteReplyEndVC;
  }

  int out_port = -1;

  if (inject) {
    out_port = -1;
  } else {
    int cur_router_id = r->GetID();
    int cur_chiplet   = g_chiplet_net->GetChipletFromRouterID(cur_router_id);
    int dst_chiplet   = g_chiplet_net->GetChipletFromNodeID(f->dest);

    const auto& cur_info = g_chiplet_net->GetRouterInfo(cur_router_id);

    auto assert_port = [&](int p) {
      assert(p >= 0 && "Route Error: direction port is -1 (non-existent neighbor)!");
      // 可选：用保存的 radix 做更强断言
      if (!g_chiplet_net->_router_radix.empty()) {
        assert(p < g_chiplet_net->_router_radix[cur_router_id] && "Route Error: out_port >= router radix!");
      }
    };

    auto route_within_chiplet = [&](const std::string &algo,
                                    const ChipletNet::RouterInfo &target_info,
                                    int node_local_if_eject) {
      int cur_x = cur_info.x;
      int cur_y = cur_info.y;

      if (algo == "yx") {
        if (cur_y < target_info.y) { out_port = cur_info.port_up; assert_port(out_port); }
        else if (cur_y > target_info.y) { out_port = cur_info.port_down; assert_port(out_port); }
        else if (cur_x < target_info.x) { out_port = cur_info.port_right; assert_port(out_port); }
        else if (cur_x > target_info.x) { out_port = cur_info.port_left; assert_port(out_port); }
        else {
          out_port = cur_info.eject_port_base + node_local_if_eject;
          if (!g_chiplet_net->_router_radix.empty()) {
            assert(out_port < g_chiplet_net->_router_radix[cur_router_id] && "Route Error: eject out_port >= radix!");
          }
        }
      } else {
        if (cur_x < target_info.x) { out_port = cur_info.port_right; assert_port(out_port); }
        else if (cur_x > target_info.x) { out_port = cur_info.port_left; assert_port(out_port); }
        else if (cur_y < target_info.y) { out_port = cur_info.port_up; assert_port(out_port); }
        else if (cur_y > target_info.y) { out_port = cur_info.port_down; assert_port(out_port); }
        else {
          out_port = cur_info.eject_port_base + node_local_if_eject;
          if (!g_chiplet_net->_router_radix.empty()) {
            assert(out_port < g_chiplet_net->_router_radix[cur_router_id] && "Route Error: eject out_port >= radix!");
          }
        }
      }
    };

    // ---------- intra-chiplet ----------
    if (cur_chiplet == dst_chiplet) {
      int dst_router_id = g_chiplet_net->getRouterFromNodeID(f->dest);
      const auto& dst_info = g_chiplet_net->GetRouterInfo(dst_router_id);
      int node_local = g_chiplet_net->getNodeLocalIndex(f->dest);
      route_within_chiplet(g_chiplet_net->getChipletLocalRoutingAlgo(dst_chiplet), dst_info, node_local);
    }
    // ---------- inter-chiplet ----------
    else {
      int next_hop_chiplet = g_chiplet_net->getChipletNextHop(cur_chiplet, dst_chiplet);
      assert(next_hop_chiplet >= 0 && "Route Error: No next-hop chiplet found!");

      // If I'm gateway to next-hop, go cross-chiplet port directly
      auto it = cur_info.connected_chiplets.find(next_hop_chiplet);
      if (it != cur_info.connected_chiplets.end()) {
        out_port = it->second;
        if (!g_chiplet_net->_router_radix.empty()) {
          assert(out_port < g_chiplet_net->_router_radix[cur_router_id] && "Route Error: cross out_port >= radix!");
        }
      } else {
        int gate_router_id = g_chiplet_net->getBoundaryTargetRouter(cur_chiplet, dst_chiplet);
        const auto& gate_info = g_chiplet_net->GetRouterInfo(gate_router_id);
        if(gate_router_id == cur_router_id) {
          assert(false && "Route Error: at gateway router but no cross-chiplet port mapping!");
        }
        // Chiplet-level next-hop selection is handled independently from
        // intra-chiplet routing. Source and transit chiplets both use their
        // own local routing policy to reach the boundary router for the next hop.
        route_within_chiplet(g_chiplet_net->getChipletLocalRoutingAlgo(cur_chiplet), gate_info, 0);
      }
    }
  }

  outputs->Clear();
  outputs->AddRange(out_port, vcBegin, vcEnd);
}

void ChipletNet::loadExplicitChipletDescriptions(const Configuration &config)
{
  _chiplets.clear();

  std::vector<std::string> files = config.GetStrArray("chiplet_config_files");
  for (size_t i = 0; i < files.size(); ++i) {
    std::ifstream input(files[i].c_str());
    if(!input) {
      Error("Cannot open chiplet config file: " + files[i]);
    }

    ChipletDescription desc;
    desc.id = static_cast<int>(i);
    desc.name = files[i];

    std::string line;
    while(std::getline(input, line)) {
      std::string key, value;
      if(!ParseAssignment(line, &key, &value)) {
        continue;
      }
      if(key == "chiplet_id") {
        desc.id = atoi(value.c_str());
      } else if(key == "coord_x") {
        desc.coord_x = atoi(value.c_str());
      } else if(key == "coord_y") {
        desc.coord_y = atoi(value.c_str());
      } else if(key == "mesh_size_x") {
        desc.mesh_size_x = atoi(value.c_str());
      } else if(key == "mesh_size_y") {
        desc.mesh_size_y = atoi(value.c_str());
      } else if(key == "nodes_per_router") {
        desc.nodes_per_router = atoi(value.c_str());
      } else if(key == "routing") {
        desc.routing = value;
      } else if(key == "name") {
        desc.name = value;
      }
    }

    if(desc.mesh_size_x <= 0 || desc.mesh_size_y <= 0) {
      Error("Chiplet config must specify positive mesh_size_x/mesh_size_y: " + files[i]);
    }
    if(desc.nodes_per_router <= 0) {
      desc.nodes_per_router = 1;
    }
    desc.router_count = desc.mesh_size_x * desc.mesh_size_y;
    desc.node_count = desc.router_count * desc.nodes_per_router;
    _chiplets.push_back(desc);
  }

  std::sort(_chiplets.begin(), _chiplets.end(),
            [](const ChipletDescription &a, const ChipletDescription &b) {
              return a.id < b.id;
            });

  for(size_t i = 0; i < _chiplets.size(); ++i) {
    if(_chiplets[i].id != static_cast<int>(i)) {
      Error("Explicit chiplet ids must be contiguous starting from 0.");
    }
  }
}

void ChipletNet::loadExplicitChipletLinks(const Configuration &config)
{
  _chiplet_links.clear();

  std::string file_name = config.GetStr("chiplet_link_file");
  if(file_name.empty()) {
    Error("Explicit chiplet topology requires chiplet_link_file.");
  }

  std::ifstream input(file_name.c_str());
  if(!input) {
    Error("Cannot open chiplet link file: " + file_name);
  }

  std::string line;
  while(std::getline(input, line)) {
    std::string cleaned = StripComments(line);
    if(cleaned.empty()) {
      continue;
    }

    std::istringstream iss(cleaned);
    std::string tag;
    iss >> tag;
    if(tag.empty()) {
      continue;
    }

    ChipletLink link;
    if(tag == "link") {
      iss >> link.src_chiplet >> link.src_x >> link.src_y
          >> link.dst_chiplet >> link.dst_x >> link.dst_y >> link.latency;
    } else {
      link.src_chiplet = atoi(tag.c_str());
      iss >> link.src_x >> link.src_y >> link.dst_chiplet
          >> link.dst_x >> link.dst_y >> link.latency;
    }

    if(!iss) {
      Error("Invalid chiplet link line: " + cleaned);
    }
    if(link.src_chiplet < 0 || link.src_chiplet >= _num_chiplets ||
       link.dst_chiplet < 0 || link.dst_chiplet >= _num_chiplets) {
      Error("Chiplet link references invalid chiplet id.");
    }
    _chiplet_links.push_back(link);
  }
}

void ChipletNet::buildExplicitChipletRoutes()
{
  _chiplet_next_hop.assign(_num_chiplets, std::map<int, int>());
  std::vector<std::vector<std::pair<int, int> > > adjacency(_num_chiplets);

  for(size_t i = 0; i < _chiplet_links.size(); ++i) {
    const ChipletLink & link = _chiplet_links[i];
    adjacency[link.src_chiplet].push_back(std::make_pair(link.dst_chiplet, link.latency));
    adjacency[link.dst_chiplet].push_back(std::make_pair(link.src_chiplet, link.latency));
  }

  for(int src = 0; src < _num_chiplets; ++src) {
    std::vector<int> dist(_num_chiplets, std::numeric_limits<int>::max());
    std::vector<int> prev(_num_chiplets, -1);
    typedef std::pair<int, int> HeapItem;
    std::priority_queue<HeapItem, std::vector<HeapItem>, std::greater<HeapItem> > pq;

    dist[src] = 0;
    pq.push(std::make_pair(0, src));

    while(!pq.empty()) {
      HeapItem item = pq.top();
      pq.pop();
      int cur_dist = item.first;
      int cur = item.second;
      if(cur_dist != dist[cur]) {
        continue;
      }
      for(size_t j = 0; j < adjacency[cur].size(); ++j) {
        int next = adjacency[cur][j].first;
        int weight = adjacency[cur][j].second;
        if(dist[cur] + weight < dist[next]) {
          dist[next] = dist[cur] + weight;
          prev[next] = cur;
          pq.push(std::make_pair(dist[next], next));
        }
      }
    }

    for(int dst = 0; dst < _num_chiplets; ++dst) {
      if(dst == src || dist[dst] == std::numeric_limits<int>::max()) {
        continue;
      }
      int hop = dst;
      while(prev[hop] != src && prev[hop] != -1) {
        hop = prev[hop];
      }
      if(prev[hop] == -1) {
        Error("Explicit chiplet topology is disconnected.");
      }
      _chiplet_next_hop[src][dst] = hop;
    }
  }
}

// ============================================================
// Size computation + init router info + decide gateways
// ============================================================
void ChipletNet::_ComputeSize(const Configuration &config) {
  _chiplet_inter_routing = "min";
  try { _chiplet_inter_routing = config.GetStr("chiplet_inter_routing"); } catch(...) {}
  _use_explicit_chiplet_files = !config.GetStrArray("chiplet_config_files").empty();

  if(_use_explicit_chiplet_files) {
    loadExplicitChipletDescriptions(config);
    _num_chiplets = static_cast<int>(_chiplets.size());
    _chiplet_routing_algorithms.assign(_num_chiplets, "xy");
    _chiplet_coords.assign(_num_chiplets, std::make_pair(-1, -1));
    _coord2chiplet.clear();

    _size = 0;
    _nodes = 0;
    for(int i = 0; i < _num_chiplets; ++i) {
      ChipletDescription & desc = _chiplets[i];
      desc.router_base = _size;
      desc.node_base = _nodes;
      desc.router_count = desc.mesh_size_x * desc.mesh_size_y;
      desc.node_count = desc.router_count * desc.nodes_per_router;
      _size += desc.router_count;
      _nodes += desc.node_count;
      _chiplet_routing_algorithms[i] = desc.routing;
      if(desc.coord_x >= 0 && desc.coord_y >= 0) {
        _chiplet_coords[i] = std::make_pair(desc.coord_x, desc.coord_y);
        _coord2chiplet[_chiplet_coords[i]] = desc.id;
      }
    }

    _channels = _size * 4;
    _cross_channel_counter = _channels;
    _routers_info.assign(_size, RouterInfo{});

    for(int c = 0; c < _num_chiplets; ++c) {
      const ChipletDescription & desc = _chiplets[c];
      for(int y = 0; y < desc.mesh_size_y; ++y) {
        for(int x = 0; x < desc.mesh_size_x; ++x) {
          int rid = getRouterID(c, x, y);
          RouterInfo info;
          info.id = rid;
          info.chiplet = c;
          info.x = x;
          info.y = y;
          info.chiplet_mesh_x = desc.mesh_size_x;
          info.chiplet_mesh_y = desc.mesh_size_y;
          info.nodes_per_router = desc.nodes_per_router;
          _routers_info[rid] = info;
        }
      }
    }

    loadExplicitChipletLinks(config);
    for(size_t i = 0; i < _chiplet_links.size(); ++i) {
      const ChipletLink & link = _chiplet_links[i];
      int src_router = getRouterID(link.src_chiplet, link.src_x, link.src_y);
      int dst_router = getRouterID(link.dst_chiplet, link.dst_x, link.dst_y);

      RouterInfo & src_info = _routers_info[src_router];
      RouterInfo & dst_info = _routers_info[dst_router];
      src_info.is_boundary = true;
      src_info.is_selected_boundary = true;
      src_info.gateway_degree += 1;
      dst_info.is_boundary = true;
      dst_info.is_selected_boundary = true;
      dst_info.gateway_degree += 1;

      _chiplets[link.src_chiplet].neighbor_gateway_router[link.dst_chiplet] = src_router;
      _chiplets[link.dst_chiplet].neighbor_gateway_router[link.src_chiplet] = dst_router;
    }

    buildExplicitChipletRoutes();
    return;
  }

  try { _num_chiplets = config.GetInt("num_chiplets"); } catch(...) { _num_chiplets = 2; }
  try { _mesh_size_x  = config.GetInt("mesh_size_x");  } catch(...) { _mesh_size_x = 2; }
  try { _mesh_size_y  = config.GetInt("mesh_size_y");  } catch(...) { _mesh_size_y = 2; }
  try { _nodes_per_router = config.GetInt("nodes_per_router"); } catch(...) { _nodes_per_router = 1; }
  try { _selected_boundary_per_side = config.GetInt("selected_boundary_per_side"); } catch(...) { _selected_boundary_per_side = 1; }

  // Chiplet grid coords
  _chiplet_coords.clear();
  _coord2chiplet.clear();

  _chiplet_grid_w = (int)std::ceil(std::sqrt((double)_num_chiplets));
  for (int i = 0; i < _num_chiplets; ++i) {
    std::pair<int,int> xy = { i % _chiplet_grid_w, i / _chiplet_grid_w };
    _chiplet_coords.push_back(xy);
    _coord2chiplet[xy] = i;
  }

  // Per-chiplet routing algorithm
  _chiplet_routing_algorithms.clear();
  for (int i = 0; i < _num_chiplets; ++i) {
    std::string key = "chiplet_" + std::to_string(i) + "_routing";
    std::string algo = "xy";
    try { algo = config.GetStr(key); } catch(...) {}
    _chiplet_routing_algorithms.push_back(algo);
  }

  // Network size
  _size  = _num_chiplets * _mesh_size_x * _mesh_size_y;
  _nodes = _size * _nodes_per_router;

  // Channels
  _channels = _size * 4;
  _cross_channel_counter = _channels;

  // Init router infos
  _routers_info.assign(_size, RouterInfo{});

  int rid = 0;
  for (int c = 0; c < _num_chiplets; ++c) {
    for (int y = 0; y < _mesh_size_y; ++y) {
      for (int x = 0; x < _mesh_size_x; ++x) {
        RouterInfo info;
        info.id = rid;
        info.chiplet = c;
        info.x = x; info.y = y;
        info.chiplet_mesh_x = _mesh_size_x;
        info.chiplet_mesh_y = _mesh_size_y;
        info.nodes_per_router = _nodes_per_router;

        // default: not gateway
        info.is_boundary = false;
        info.is_selected_boundary = false;
        info.gateway_degree = 0;

        info.port_right = info.port_left = info.port_up = info.port_down = -1;
        info.mesh_out_degree = 0;
        info.eject_port_base = 0;
        info.inter_port_base = 0;
        info.inter_count = 0;
        info.connected_chiplets.clear();

        _routers_info[rid] = info;
        ++rid;
      }
    }
  }

  // Decide gateways: for each chiplet, for each existing neighbor direction, mark ONE router as gateway
  for (int c = 0; c < _num_chiplets; ++c) {
    auto cc = _chiplet_coords[c];

    auto mark_gateway = [&](int dx, int dy) {
      int nb = getNeighborChiplet(c, dx, dy);
      if (nb < 0) return;

      int gate_rid = pickGatewayRouterID(c, dx, dy);
      auto &ginfo = _routers_info[gate_rid];

      ginfo.is_selected_boundary = true;
      ginfo.is_boundary = true;

      // gateway_degree: number of neighbor chiplets this gateway router needs to connect
      ginfo.gateway_degree += 1;
    };

    // right/left/down/up
    mark_gateway(+1, 0);
    mark_gateway(-1, 0);
    mark_gateway(0, +1);
    mark_gateway(0, -1);
  }
}

// ============================================================
// BuildNet: compute radix, create routers, connect mesh, nodes, chiplets
// ============================================================
void ChipletNet::_BuildNet(const Configuration &config) {
  cout << "[DEBUG] ChipletNet::_BuildNet: Start" << endl;

  _router_radix.assign(_routers_info.size(), 0);

  // 1) compute radix per router (must match AddOutputChannel order)
  for (size_t i = 0; i < _routers_info.size(); ++i) {
    const auto &info = _routers_info[i];
    int x = info.x, y = info.y;
    int mesh_size_x = info.chiplet_mesh_x;
    int mesh_size_y = info.chiplet_mesh_y;

    int mesh_deg = 0;
    if (x < mesh_size_x - 1) mesh_deg++;
    if (x > 0)                mesh_deg++;
    if (y < mesh_size_y - 1) mesh_deg++;
    if (y > 0)                mesh_deg++;

    int node_ports = info.nodes_per_router;
    int inter_ports = info.is_selected_boundary ? info.gateway_degree : 0;

    _router_radix[i] = mesh_deg + node_ports + inter_ports;

    cout << "[DEBUG] Router " << info.id
         << " C" << info.chiplet
         << " (" << info.x << "," << info.y << ") "
         << " gateway=" << (info.is_selected_boundary ? "YES" : "NO")
         << " mesh_deg=" << mesh_deg
         << " node_ports=" << node_ports
         << " inter_ports=" << inter_ports
         << " radix=" << _router_radix[i]
         << endl;
  }

  // 2) create routers
  for (size_t i = 0; i < _routers_info.size(); ++i) {
    const auto &info = _routers_info[i];
    std::ostringstream oss;
    oss << "R_C" << info.chiplet << "_" << info.x << "_" << info.y;

    int radix = _router_radix[i];
    _routers[info.id] = Router::NewRouter(config, this, oss.str(), info.id, radix, radix);
    _timed_modules.push_back(_routers[info.id]);
  }

  // 3) connect intra-chiplet mesh (adds mesh output ports FIRST and records port indices)
  for (int c = 0; c < _num_chiplets; ++c) {
    int mesh_size_x = _mesh_size_x;
    int mesh_size_y = _mesh_size_y;
    if(_use_explicit_chiplet_files) {
      const ChipletDescription & desc = getChipletDescription(c);
      mesh_size_x = desc.mesh_size_x;
      mesh_size_y = desc.mesh_size_y;
    }
    for (int y = 0; y < mesh_size_y; ++y) {
      for (int x = 0; x < mesh_size_x; ++x) {
        connectMeshRouters(c, getRouterID(c, x, y), x, y);
      }
    }
  }

  // 4) connect nodes (adds node eject output ports SECOND)
  int node_id = 0;
  for (size_t rid = 0; rid < _routers_info.size(); ++rid) {
    int nodes_per_router = _routers_info[rid].nodes_per_router;
    for (int n = 0; n < nodes_per_router; ++n) {
      _routers[rid]->AddInputChannel(_inject[node_id], _inject_cred[node_id]);
      _routers[rid]->AddOutputChannel(_eject[node_id], _eject_cred[node_id]);
      node_id++;
    }
  }

  // 5) connect chiplets (adds cross-chiplet output ports LAST)
  if(_use_explicit_chiplet_files) {
    connectChipletsExplicit();
  } else {
    connectChipletsInMesh();
  }

  cout << "ChipletNet Construction Complete." << endl;
}

// ============================================================
// Router/Node IDs
// ============================================================
int ChipletNet::getRouterID(int chiplet, int x, int y) const {
  if(_use_explicit_chiplet_files) {
    const ChipletDescription & desc = getChipletDescription(chiplet);
    return desc.router_base + y * desc.mesh_size_x + x;
  }
  return chiplet * (_mesh_size_x * _mesh_size_y) + y * _mesh_size_x + x;
}

int ChipletNet::getNodeID(int chiplet, int router_x, int router_y, int node_idx) const {
  if(_use_explicit_chiplet_files) {
    const ChipletDescription & desc = getChipletDescription(chiplet);
    int local_router = router_y * desc.mesh_size_x + router_x;
    return desc.node_base + local_router * desc.nodes_per_router + node_idx;
  }
  int rid = getRouterID(chiplet, router_x, router_y);
  return rid * _nodes_per_router + node_idx;
}

int ChipletNet::getRouterFromNodeID(int node_id) const {
  if(_use_explicit_chiplet_files) {
    for(size_t i = 0; i < _chiplets.size(); ++i) {
      const ChipletDescription & desc = _chiplets[i];
      if(node_id >= desc.node_base && node_id < (desc.node_base + desc.node_count)) {
        int local_node = node_id - desc.node_base;
        int local_router = local_node / desc.nodes_per_router;
        return desc.router_base + local_router;
      }
    }
    assert(false && "Invalid node id.");
  }
  return node_id / _nodes_per_router;
}

int ChipletNet::getNodeLocalIndex(int node_id) const {
  if(_use_explicit_chiplet_files) {
    const ChipletDescription & desc = getChipletDescription(GetChipletFromNodeID(node_id));
    int local_node = node_id - desc.node_base;
    return local_node % desc.nodes_per_router;
  }
  return node_id % _nodes_per_router;
}

const ChipletNet::ChipletDescription & ChipletNet::getChipletDescription(int chiplet) const {
  assert(chiplet >= 0 && chiplet < static_cast<int>(_chiplets.size()));
  return _chiplets[chiplet];
}

ChipletNet::ChipletDescription & ChipletNet::getChipletDescription(int chiplet) {
  assert(chiplet >= 0 && chiplet < static_cast<int>(_chiplets.size()));
  return _chiplets[chiplet];
}

std::string ChipletNet::getChipletLocalRoutingAlgo(int chiplet) const {
  std::string algo = "xy";
  if(chiplet >= 0 && chiplet < static_cast<int>(_chiplet_routing_algorithms.size())) {
    algo = _chiplet_routing_algorithms[chiplet];
  }
  return algo;
}

int ChipletNet::getChipletNextHop(int cur_chiplet, int dst_chiplet) const {
  if(cur_chiplet == dst_chiplet) {
    return dst_chiplet;
  }

  if(_chiplet_inter_routing == "dor") {
    std::pair<int, int> cur_cc = _chiplet_coords[cur_chiplet];
    std::pair<int, int> dst_cc = _chiplet_coords[dst_chiplet];
    assert(cur_cc.first >= 0 && cur_cc.second >= 0 && "DOR requires chiplet coordinates.");
    assert(dst_cc.first >= 0 && dst_cc.second >= 0 && "DOR requires chiplet coordinates.");

    std::pair<int, int> next_cc = cur_cc;
    if(cur_cc.first < dst_cc.first) {
      next_cc.first += 1;
    } else if(cur_cc.first > dst_cc.first) {
      next_cc.first -= 1;
    } else if(cur_cc.second < dst_cc.second) {
      next_cc.second += 1;
    } else if(cur_cc.second > dst_cc.second) {
      next_cc.second -= 1;
    }

    std::map<std::pair<int, int>, int>::const_iterator it = _coord2chiplet.find(next_cc);
    assert(it != _coord2chiplet.end() && "DOR chiplet route stepped into a missing chiplet coordinate.");
    return it->second;
  }

  if(_use_explicit_chiplet_files) {
    const std::map<int, int> & next_hops = _chiplet_next_hop[cur_chiplet];
    std::map<int, int>::const_iterator hop_it = next_hops.find(dst_chiplet);
    assert(hop_it != next_hops.end() && "Route Error: No chiplet-level path found!");
    return hop_it->second;
  }

  std::pair<int, int> cur_cc = _chiplet_coords[cur_chiplet];
  std::pair<int, int> dst_cc = _chiplet_coords[dst_chiplet];
  if(cur_cc.first < dst_cc.first) return getNeighborChiplet(cur_chiplet, +1, 0);
  if(cur_cc.first > dst_cc.first) return getNeighborChiplet(cur_chiplet, -1, 0);
  if(cur_cc.second < dst_cc.second) return getNeighborChiplet(cur_chiplet, 0, +1);
  return getNeighborChiplet(cur_chiplet, 0, -1);
}

int ChipletNet::getGatewayRouterForNeighbor(int chiplet, int next_hop_chiplet) const {
  if(_use_explicit_chiplet_files) {
    const ChipletDescription & chiplet_desc = getChipletDescription(chiplet);
    std::map<int, int>::const_iterator gate_it =
      chiplet_desc.neighbor_gateway_router.find(next_hop_chiplet);
    assert(gate_it != chiplet_desc.neighbor_gateway_router.end() &&
           "Route Error: Missing local gateway router for next-hop chiplet!");
    return gate_it->second;
  }

  std::pair<int, int> cur_cc = _chiplet_coords[chiplet];
  std::pair<int, int> next_cc = _chiplet_coords[next_hop_chiplet];
  int dx = 0;
  int dy = 0;
  if(cur_cc.first < next_cc.first) dx = +1;
  else if(cur_cc.first > next_cc.first) dx = -1;
  else if(cur_cc.second < next_cc.second) dy = +1;
  else if(cur_cc.second > next_cc.second) dy = -1;
  return pickGatewayRouterID(chiplet, dx, dy);
}

int ChipletNet::getBoundaryTargetRouter(int cur_chiplet, int dst_chiplet) const {
  int next_hop_chiplet = getChipletNextHop(cur_chiplet, dst_chiplet);
  assert(next_hop_chiplet >= 0 && "Route Error: No next-hop chiplet found!");
  return getGatewayRouterForNeighbor(cur_chiplet, next_hop_chiplet);
}

// ============================================================
// Neighbor chiplet in chiplet grid
// ============================================================
int ChipletNet::getNeighborChiplet(int chiplet_id, int dx, int dy) const {
  auto cc = _chiplet_coords[chiplet_id];
  std::pair<int,int> nb = { cc.first + dx, cc.second + dy };
  auto it = _coord2chiplet.find(nb);
  if (it == _coord2chiplet.end()) return -1;
  return it->second;
}

// ============================================================
// Gateway selection (stable): edge midpoint
// dx,dy: (+1,0)=right, (-1,0)=left, (0,+1)=down, (0,-1)=up
// ============================================================
int ChipletNet::pickGatewayRouterID(int chiplet, int dx, int dy) const {
  int gx = _mesh_size_x / 2;
  int gy = _mesh_size_y / 2;

  if (dx == +1 && dy == 0) { // East
    gx = _mesh_size_x - 1;
    gy = _mesh_size_y / 2;
  } else if (dx == -1 && dy == 0) { // West
    gx = 0;
    gy = _mesh_size_y / 2;
  } else if (dx == 0 && dy == +1) { // Down
    gx = _mesh_size_x / 2;
    gy = 0;
  } else if (dx == 0 && dy == -1) { // Up
    gx = _mesh_size_x / 2;
    gy = _mesh_size_y - 1;
  } else {
    assert(false && "pickGatewayRouterID: invalid direction");
  }

  return getRouterID(chiplet, gx, gy);
}

// ============================================================
// Connect intra-chiplet mesh and record EXACT output port indices
// Output add order: Right -> Left -> Up -> Down (if exists)
// ============================================================
void ChipletNet::connectMeshRouters(int chiplet, int router_id, int x, int y) {
  auto &info = GetRouterInfoModifiable(router_id);
  int mesh_w = info.chiplet_mesh_x;
  int mesh_h = info.chiplet_mesh_y;

  // internal channel mapping stays rid*4 + dir (dir:0R,1L,2U,3D) for CHANNEL IDs only
  auto get_internal_chan = [&](int rid, int dir) { return rid * 4 + dir; };

  int mesh_out_idx = 0;

  // Right
  if (x < mesh_w - 1) {
    int nb = getRouterID(chiplet, x + 1, y);
    int ch = get_internal_chan(router_id, 0);

    _chan[ch]->SetLatency(1);
    _chan_cred[ch]->SetLatency(1);

    // record exact out_port index for Right
    info.port_right = mesh_out_idx++;
    _routers[router_id]->AddOutputChannel(_chan[ch], _chan_cred[ch]);
    _routers[nb]->AddInputChannel(_chan[ch], _chan_cred[ch]);
  }

  // Left
  if (x > 0) {
    int nb = getRouterID(chiplet, x - 1, y);
    int ch = get_internal_chan(router_id, 1);

    _chan[ch]->SetLatency(1);
    _chan_cred[ch]->SetLatency(1);

    info.port_left = mesh_out_idx++;
    _routers[router_id]->AddOutputChannel(_chan[ch], _chan_cred[ch]);
    _routers[nb]->AddInputChannel(_chan[ch], _chan_cred[ch]);
  }

  // Up (y+1)
  if (y < mesh_h - 1) {
    int nb = getRouterID(chiplet, x, y + 1);
    int ch = get_internal_chan(router_id, 2);

    _chan[ch]->SetLatency(1);
    _chan_cred[ch]->SetLatency(1);

    info.port_up = mesh_out_idx++;
    _routers[router_id]->AddOutputChannel(_chan[ch], _chan_cred[ch]);
    _routers[nb]->AddInputChannel(_chan[ch], _chan_cred[ch]);
  }

  // Down (y-1)
  if (y > 0) {
    int nb = getRouterID(chiplet, x, y - 1);
    int ch = get_internal_chan(router_id, 3);

    _chan[ch]->SetLatency(1);
    _chan_cred[ch]->SetLatency(1);

    info.port_down = mesh_out_idx++;
    _routers[router_id]->AddOutputChannel(_chan[ch], _chan_cred[ch]);
    _routers[nb]->AddInputChannel(_chan[ch], _chan_cred[ch]);
  }

  info.mesh_out_degree = mesh_out_idx;
  info.eject_port_base = info.mesh_out_degree;
  info.inter_port_base = info.mesh_out_degree + info.nodes_per_router;
  // inter_count starts at 0
}

// ============================================================
// Connect chiplets: ONLY connect right and down neighbors to avoid duplicates
// Each adjacency uses exactly 1 gateway router per side
// ============================================================
void ChipletNet::connectChipletsInMesh() {
  for (int c = 0; c < _num_chiplets; ++c) {
    auto cc = _chiplet_coords[c];

    // right neighbor
    {
      int d = getNeighborChiplet(c, +1, 0);
      if (d >= 0) {
        int src_r = pickGatewayRouterID(c, +1, 0);
        int dst_r = pickGatewayRouterID(d, -1, 0);
        connectSelectedBoundary(src_r, dst_r, 5);
      }
    }

    // down neighbor (+y)
    {
      int d = getNeighborChiplet(c, 0, +1);
      if (d >= 0) {
        int src_r = pickGatewayRouterID(c, 0, +1);
        int dst_r = pickGatewayRouterID(d, 0, -1);
        connectSelectedBoundary(src_r, dst_r, 5);
      }
    }
  }
}

void ChipletNet::connectChipletsExplicit() {
  for(size_t i = 0; i < _chiplet_links.size(); ++i) {
    const ChipletLink & link = _chiplet_links[i];
    int src_router = getRouterID(link.src_chiplet, link.src_x, link.src_y);
    int dst_router = getRouterID(link.dst_chiplet, link.dst_x, link.dst_y);
    connectSelectedBoundary(src_router, dst_router, link.latency);
  }
}

// ============================================================
// Connect two gateway routers bidirectionally
// Cross out_port index is computed from *recorded* base:
//   out_port = inter_port_base + inter_count
// then inter_count++
// ============================================================
void ChipletNet::connectSelectedBoundary(int local_router_id, int peer_router_id, int latency) {
  auto &local_info = GetRouterInfoModifiable(local_router_id);
  auto &peer_info  = GetRouterInfoModifiable(peer_router_id);

  // Sanity: must be gateways
  assert(local_info.is_selected_boundary && peer_info.is_selected_boundary);

  // Compute next cross-port indices
  int local_port_idx = local_info.inter_port_base + local_info.inter_count;
  int peer_port_idx  = peer_info.inter_port_base  + peer_info.inter_count;

  // Verify within radix (strongly helps debugging)
  if (!_router_radix.empty()) {
    assert(local_port_idx < _router_radix[local_router_id] && "Cross port exceeds local radix!");
    assert(peer_port_idx  < _router_radix[peer_router_id]  && "Cross port exceeds peer radix!");
  }

  // Record mapping: to peer chiplet use local_port_idx
  local_info.connected_chiplets[peer_info.chiplet] = local_port_idx;
  peer_info.connected_chiplets[local_info.chiplet] = peer_port_idx;

  // Increment inter_count
  local_info.inter_count++;
  peer_info.inter_count++;

  std::ostringstream local_adapter_name;
  local_adapter_name << "boundary_r" << local_router_id << "_to_r" << peer_router_id;
  D2DAdapter * local_adapter =
    new D2DAdapter(*Configuration::GetTheConfig(), this, local_adapter_name.str(),
                   local_router_id, peer_router_id);
  _d2d_adapters.push_back(local_adapter);
  _timed_modules.push_back(local_adapter);

  std::ostringstream peer_adapter_name;
  peer_adapter_name << "boundary_r" << peer_router_id << "_to_r" << local_router_id;
  D2DAdapter * peer_adapter =
    new D2DAdapter(*Configuration::GetTheConfig(), this, peer_adapter_name.str(),
                   peer_router_id, local_router_id);
  _d2d_adapters.push_back(peer_adapter);
  _timed_modules.push_back(peer_adapter);

  // local router -> local adapter
  FlitChannel * local_tx_flit = new FlitChannel(this, local_adapter_name.str() + "_router_tx", _classes);
  CreditChannel * local_tx_credit = new CreditChannel(this, local_adapter_name.str() + "_router_tx_credit");
  _routers[local_router_id]->AddOutputChannel(local_tx_flit, local_tx_credit);
  local_adapter->ConnectLocalTx(local_tx_flit, local_tx_credit);
  _timed_modules.push_back(local_tx_flit);
  _timed_modules.push_back(local_tx_credit);

  // peer router -> peer adapter
  FlitChannel * peer_tx_flit = new FlitChannel(this, peer_adapter_name.str() + "_router_tx", _classes);
  CreditChannel * peer_tx_credit = new CreditChannel(this, peer_adapter_name.str() + "_router_tx_credit");
  _routers[peer_router_id]->AddOutputChannel(peer_tx_flit, peer_tx_credit);
  peer_adapter->ConnectLocalTx(peer_tx_flit, peer_tx_credit);
  _timed_modules.push_back(peer_tx_flit);
  _timed_modules.push_back(peer_tx_credit);

  // local adapter -> local router
  FlitChannel * local_rx_flit = new FlitChannel(this, local_adapter_name.str() + "_router_rx", _classes);
  CreditChannel * local_rx_credit = new CreditChannel(this, local_adapter_name.str() + "_router_rx_credit");
  local_adapter->ConnectLocalRx(local_rx_flit, local_rx_credit);
  _routers[local_router_id]->AddInputChannel(local_rx_flit, local_rx_credit);
  _timed_modules.push_back(local_rx_flit);
  _timed_modules.push_back(local_rx_credit);

  // peer adapter -> peer router
  FlitChannel * peer_rx_flit = new FlitChannel(this, peer_adapter_name.str() + "_router_rx", _classes);
  CreditChannel * peer_rx_credit = new CreditChannel(this, peer_adapter_name.str() + "_router_rx_credit");
  peer_adapter->ConnectLocalRx(peer_rx_flit, peer_rx_credit);
  _routers[peer_router_id]->AddInputChannel(peer_rx_flit, peer_rx_credit);
  _timed_modules.push_back(peer_rx_flit);
  _timed_modules.push_back(peer_rx_credit);

  // UCIE forward local -> peer
  int ucie_latency = latency;
  if(ucie_latency <= 0) {
    ucie_latency = GetConfigIntOrDefault("ucie_link_latency", 1);
  }

  int serdes_ratio = GetConfigIntOrDefault("ucie_serdes_ratio", 1);
  double lane_width = GetConfigFloatOrDefault("ucie_lane_width", 1.0);
  double beats_per_cycle = static_cast<double>(serdes_ratio) * lane_width;

  UciePhyBeatChannel * local_to_peer = new UciePhyBeatChannel(this, local_adapter_name.str() + "_ucie_data");
  UcieFlowControlChannel * peer_to_local_flow =
    new UcieFlowControlChannel(this, local_adapter_name.str() + "_ucie_flow_control");
  int ready_feedback_delay = GetConfigIntOrDefault("ucie_ready_feedback_delay", -1);
  if(ready_feedback_delay < 0) {
    ready_feedback_delay = ucie_latency;
  }
  local_to_peer->SetLatency(ucie_latency);
  local_to_peer->SetLaneWidth(beats_per_cycle);
  peer_to_local_flow->SetLatency(std::max(1, ready_feedback_delay));
  local_adapter->ConnectRemoteTx(local_to_peer, peer_to_local_flow);
  peer_adapter->ConnectRemoteRx(local_to_peer, peer_to_local_flow);
  _ucie_data_channels.push_back(local_to_peer);
  _ucie_flow_control_channels.push_back(peer_to_local_flow);
  _timed_modules.push_back(local_to_peer);
  _timed_modules.push_back(peer_to_local_flow);

  // UCIE reverse peer -> local
  UciePhyBeatChannel * peer_to_local = new UciePhyBeatChannel(this, peer_adapter_name.str() + "_ucie_data");
  UcieFlowControlChannel * local_to_peer_flow =
    new UcieFlowControlChannel(this, peer_adapter_name.str() + "_ucie_flow_control");
  peer_to_local->SetLatency(ucie_latency);
  peer_to_local->SetLaneWidth(beats_per_cycle);
  local_to_peer_flow->SetLatency(std::max(1, ready_feedback_delay));
  peer_adapter->ConnectRemoteTx(peer_to_local, local_to_peer_flow);
  local_adapter->ConnectRemoteRx(peer_to_local, local_to_peer_flow);
  _ucie_data_channels.push_back(peer_to_local);
  _ucie_flow_control_channels.push_back(local_to_peer_flow);
  _timed_modules.push_back(peer_to_local);
  _timed_modules.push_back(local_to_peer_flow);

  int initial_remote_window = GetConfigIntOrDefault("ucie_rx_buffer_size", 8);
  if(initial_remote_window <= 0) {
    initial_remote_window = 8;
  }
  local_adapter->SetInitialRemoteWindow(initial_remote_window);
  peer_adapter->SetInitialRemoteWindow(initial_remote_window);

  cout << "CrossLink: C" << local_info.chiplet << "::R" << local_router_id
       << " (port " << local_port_idx << ") <--> "
       << "C" << peer_info.chiplet  << "::R" << peer_router_id
       << " (port " << peer_port_idx << ")"
       << endl;
}

// ============================================================
// RouterInfo / coordinate helper
// ============================================================
int ChipletNet::GetChipletFromRouterID(int router_id) const { return _routers_info[router_id].chiplet; }
int ChipletNet::GetChipletFromNodeID(int node_id) const {
  if(_use_explicit_chiplet_files) {
    for(size_t i = 0; i < _chiplets.size(); ++i) {
      const ChipletDescription & desc = _chiplets[i];
      if(node_id >= desc.node_base && node_id < (desc.node_base + desc.node_count)) {
        return desc.id;
      }
    }
    assert(false && "Invalid node id.");
  }
  return GetChipletFromRouterID(node_id / _nodes_per_router);
}
int ChipletNet::GetRouterXFromID(int router_id) const { return _routers_info[router_id].x; }
int ChipletNet::GetRouterYFromID(int router_id) const { return _routers_info[router_id].y; }

ChipletNet::RouterInfo& ChipletNet::GetRouterInfoModifiable(int router_id) { return _routers_info[router_id]; }
const ChipletNet::RouterInfo& ChipletNet::GetRouterInfo(int router_id) const { return _routers_info[router_id]; }

void ChipletNet::DisplayD2DStats(std::ostream & os) const
{
  os << "====== D2D Adapter Statistics ======" << std::endl;
  for(size_t i = 0; i < _d2d_adapters.size(); ++i) {
    if(_d2d_adapters[i]) {
      _d2d_adapters[i]->Display(os);
    }
  }
}
