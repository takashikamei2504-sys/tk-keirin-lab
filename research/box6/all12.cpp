// Enumerate the Cartesian start, second and third position masks for 9 cars.
#include <array>
#include <iostream>
#include <vector>
#include <string>
using namespace std;
using Totals = array<long long,3>; // calendar year payout per 100 yen
int main(int argc, char** argv) {
    const int ticket_count = argc >= 2 ? stoi(argv[1]) : 12;
    const bool list_masks = argc == 3 && string(argv[2]) == "--list";
    Totals paid[9][9][9]{};
    int year, first, second, third, yen;
    while (cin >> year >> first >> second >> third >> yen)
        paid[first-1][second-1][third-1][year-2024] += yen;
    array<int,512> count{};
    array<vector<int>,512> cars;
    for(int m=1;m<512;++m){
        for(int i=0;i<9;++i) if(m&(1<<i)) cars[m].push_back(i);
        count[m]=cars[m].size();
    }
    array<long long,3> best{-1,-1,-1};
    array<array<int,3>,3> winner{};
    array<int,3> ties{};
    long long distinct=0;
    for(int a=1;a<512;++a) for(int b=1;b<512;++b) {
        int pairs=count[a]*count[b]-count[a&b];
        if(!pairs) continue;
        for(int c=1;c<512;++c) {
            int n=pairs*count[c]-count[a&c]*count[b]-count[b&c]*count[a]+2*count[a&b&c];
            if(n!=ticket_count) continue;
            int ua=0,ub=0,uc=0;
            Totals sums{};
            for(int i:cars[a]) for(int j:cars[b]) if(i!=j) for(int k:cars[c]) if(i!=k && j!=k) {
                ua|=1<<i; ub|=1<<j; uc|=1<<k;
                for(int t=0;t<3;++t) sums[t]+=paid[i][j][k][t];
            }
            if(a!=ua || b!=ub || c!=uc) continue;
            ++distinct;
            if(list_masks) {
                cout << a << ' ' << b << ' ' << c << '\n';
                continue;
            }
            long long cumulative=0;
            for(int t=0;t<3;++t) {
                cumulative+=sums[t];
                if(cumulative>best[t]) {
                    best[t]=cumulative;winner[t]={a,b,c};ties[t]=0;
                }
                if(cumulative==best[t]) ++ties[t];
            }
        }
    }
    if(list_masks) return 0;
    cout<<distinct<<'\n';
    for(int t=0;t<3;++t) cout<<winner[t][0]<<' '<<winner[t][1]<<' '<<winner[t][2]<<' '<<best[t]<<' '<<ties[t]<<'\n';
}
